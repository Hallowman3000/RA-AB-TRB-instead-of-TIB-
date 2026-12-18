#property strict
#property version "1.00"
#include "Parameters.mqh"
#include "Bars.mqh"
#include "Execution.mqh"

string stateFile;
int lockHandle=INVALID_HANDLE;
uint configId;
bool halted=false;

uint Fingerprint(string key) {
   uint h=2166136261;
   for(int i=0;i<StringLen(key);i++) h=(h^StringGetCharacter(key,i))*16777619;
   return h;
}
string StreamKey(Builder &b) {
   return StringFormat("|%d|%.17g|%.17g|%.17g|%.17g|%.17g|%.17g",b.mode,b.length,b.q,b.wl,b.wq,b.base,b.rho);
}
uint Digest() {
   uchar bytes[];
   if(!StructToCharArray(s,bytes)) return 0;
   uint h=configId;
   for(int i=0;i<ArraySize(bytes);i++) h=(h^bytes[i])*16777619;
   return h;
}
// Persist before taking an action. A crash can miss a signal but cannot resubmit it.
bool Save() {
   if(Execution!=DemoOnly) return true;
   string tmp=stateFile+".tmp";
   int f=FileOpen(tmp,FILE_WRITE|FILE_BIN);
   if(f==INVALID_HANDLE) return false;
   uint hash=Digest();
   bool ok=hash!=0 && FileWriteStruct(f,s)==sizeof(s) && FileWriteInteger(f,(int)hash)==4;
   FileFlush(f); FileClose(f);
   return ok && FileMove(tmp,0,stateFile,FILE_REWRITE);
}
bool Restore() {
   if(Execution!=DemoOnly) return true;
   stateFile=StringFormat("TRB_%I64d_%s_%I64u.bin",AccountInfoInteger(ACCOUNT_LOGIN),_Symbol,Magic);
   lockHandle=FileOpen(stateFile+".lock",FILE_BIN|FILE_WRITE);
   if(lockHandle==INVALID_HANDLE) return false;
   configId=Fingerprint("v1|"+AccountInfoString(ACCOUNT_SERVER)+"|"+ModelVersion+"|"+(string)CutoffMs
                        +StreamKey(s.fine)+StreamKey(s.coarse));
   if(!FileIsExist(stateFile)) return true;
   int f=FileOpen(stateFile,FILE_BIN|FILE_READ);
   if(f==INVALID_HANDLE) return false;
   bool ok=FileSize(f)==sizeof(s)+4 && FileReadStruct(f,s)==sizeof(s);
   uint saved=(uint)FileReadInteger(f);
   FileClose(f);
   return ok && saved!=0 && saved==Digest() && s.ms>CutoffMs && s.ordinal>0;
}
int OnInit() {
   halted=false; uncertain=false;
   if(!SettingsOK() || !InitializeModel()) return INIT_PARAMETERS_INCORRECT;
   if(!Restore()) {
      Print("Checkpoint or instance lock invalid. Reconcile before restarting.");
      return INIT_FAILED;
   }
   Print(ModelVersion," init mode=",EnumToString(Execution)," seq=",s.seq," ms=",s.ms," hedging=",hedging);
   for(int i=PositionsTotal()-1;i>=0;i--) {
      ulong ticket=PositionGetTicket(i);
      if(ticket && PositionGetString(POSITION_SYMBOL)==_Symbol)
         Print("reconcile ticket=",ticket," owned=",Own(ticket));
   }
   if(!MQLInfoInteger(MQL_TESTER) && !EventSetTimer(1)) return INIT_FAILED;
   return INIT_SUCCEEDED;
}
void OnDeinit(const int reason) {
   EventKillTimer();
   if(lockHandle!=INVALID_HANDLE) FileClose(lockHandle);
   lockHandle=INVALID_HANDLE;
}
void Halt(string reason) {
   halted=true;
   Decision("HALT "+reason+"; inspect positions and checkpoint");
}
void Pump() {
   if(halted) return;
   MqlTick now,rows[];
   if(!SymbolInfoTick(_Symbol,now) || now.time_msc<=CutoffMs) return;
   // Inclusive cursor. Verify the last processed quote before skipping the prefix.
   long from=s.ms>0?s.ms:now.time_msc;
   if(now.time_msc<from) { Halt("clock regression"); return; }
   ResetLastError();
   int n=CopyTicksRange(_Symbol,rows,COPY_TICKS_INFO,(ulong)from,(ulong)now.time_msc);
   int error=GetLastError();
   if(n<0 || error!=0) { Print("history unavailable ",error); return; }
   int offset=s.ordinal;
   if(offset>0 && (n<offset || rows[offset-1].time_msc!=s.ms ||
      rows[offset-1].bid!=s.bid || rows[offset-1].ask!=s.ask)) { Halt("cursor mismatch"); return; }
   if(n<=offset) return;
   bool closed=false;
   for(int i=offset;i<n;i++) {
      MqlTick t=rows[i];
      if(t.time_msc<s.ms || !Positive(t.bid) || !Positive(t.ask+t.bid) || t.ask<t.bid) {
         Halt("invalid quote"); return;
      }
      s.ordinal=t.time_msc==s.ms?s.ordinal+1:1;
      s.ms=t.time_msc; s.seq++; s.ask=t.ask; s.bid=t.bid;
      double mid=(t.bid+t.ask)/2;
      if(s.seq>1 && mid!=s.mid) s.sign=mid>s.mid?1:-1;
      s.mid=mid;
      closed=false;
      if(s.sign!=0) {
         bool fine=Push(s.fine,false);
         bool coarse=Push(s.coarse,true);
         closed=fine || coarse;
         if(closed) {
            for(int j=0;j<3;j++) {
               if(!Probability(s.macro[j]) || !Probability(s.provisional[j]) ||
                  !MathIsValidNumber(s.mixed[j]) || s.mixed[j]<0 || s.mixed[j]>1.00000001) {
                  Halt("invalid inference"); return;
               }
            }
            if(i<n-1) Decision("history only");
         }
      }
   }
   if(!Save()) { Halt("cannot persist"); return; }
   if(CurrentQuote()) Manage(closed);
   else if(closed) Decision("stale quote");
}
void OnTick() { Pump(); }
void OnTimer() { Pump(); }
void OnTradeTransaction(const MqlTradeTransaction &tx,const MqlTradeRequest &request,const MqlTradeResult &result) {
   if(tx.type==TRADE_TRANSACTION_DEAL_ADD && tx.symbol==_Symbol && HistoryDealSelect(tx.deal)
      && (ulong)HistoryDealGetInteger(tx.deal,DEAL_MAGIC)==Magic)
      Print(ModelVersion," fill seq=",s.seq," ms=",HistoryDealGetInteger(tx.deal,DEAL_TIME_MSC),
            " ticket=",tx.deal," type=",EnumToString(tx.deal_type)," price=",tx.price," volume=",tx.volume);
}
