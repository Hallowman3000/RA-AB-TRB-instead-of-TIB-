enum ExecutionMode { DryRun, TesterOnly, DemoOnly };
input ExecutionMode Execution=DryRun;
input bool DemoOptIn=false;
input ulong Magic=26041503;
input double EntryMacro=0.65;
input double EntryImpulse=0.55;
input double ExitMacro=0.45;
input double ExitPullback=0.60;
input bool Longs=true;
input bool Shorts=true;
input int StartHour=0;
input int EndHour=24;
input int SpreadPoints=50;
input int StopPoints=500;
input int TrailTrigger=300;
input int TrailDistance=200;
input int LegLimit=1;
input double RiskFraction=0.005;
input ulong DeviationPoints=5;
double tickSize;
bool hedging,uncertain=false;

bool CanSend() {
   if(MQLInfoInteger(MQL_TESTER)) return Execution==TesterOnly;
   return Execution==DemoOnly && DemoOptIn && AccountInfoInteger(ACCOUNT_TRADE_MODE)==ACCOUNT_TRADE_MODE_DEMO
          && AccountInfoInteger(ACCOUNT_LOGIN)>0 && TerminalInfoInteger(TERMINAL_CONNECTED);
}
bool SettingsOK() {
   tickSize=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
   hedging=(AccountInfoInteger(ACCOUNT_MARGIN_MODE)==ACCOUNT_MARGIN_MODE_RETAIL_HEDGING);
   return StringFind(_Symbol,"XAUUSD")==0 && Positive(_Point) && Positive(tickSize) && Magic>0
      && (Execution==DryRun || CanSend()) && Probability(EntryMacro) && EntryMacro>0.5
      && Probability(EntryImpulse) && Probability(ExitMacro) && Probability(ExitPullback)
      && StartHour>=0 && StartHour<24 && EndHour>StartHour && EndHour<=24 && SpreadPoints>=0
      && StopPoints>0 && TrailTrigger>=0 && TrailDistance>0 && LegLimit>0 && Positive(RiskFraction) && RiskFraction<=1;
}
void Decision(string reason) {
   Print(ModelVersion," decision seq=",s.seq," ms=",s.ms," ",reason);
}
// For netting, a matching position magic alone is insufficient.
bool Own(ulong ticket) {
   if(!PositionSelectByTicket(ticket) || PositionGetString(POSITION_SYMBOL)!=_Symbol ||
      (ulong)PositionGetInteger(POSITION_MAGIC)!=Magic) return false;
   if(hedging) return true;
   if(!HistorySelectByPosition(PositionGetInteger(POSITION_IDENTIFIER))) return false;
   bool seen=false;
   for(int k=0;k<HistoryDealsTotal();k++) {
      ulong deal=HistoryDealGetTicket(k);
      if(!deal) return false;
      long type=HistoryDealGetInteger(deal,DEAL_TYPE);
      if(type==DEAL_TYPE_BUY || type==DEAL_TYPE_SELL) {
         if((ulong)HistoryDealGetInteger(deal,DEAL_MAGIC)!=Magic) return false;
         seen=true;
      }
   }
   return seen;
}
bool Busy() {
   for(int i=OrdersTotal()-1;i>=0;i--) {
      if(!OrderGetTicket(i)) return true;
      if(OrderGetString(ORDER_SYMBOL)==_Symbol && (!hedging || (ulong)OrderGetInteger(ORDER_MAGIC)==Magic)) return true;
   }
   return false;
}
bool CurrentQuote() {
   MqlTick q;
   return SymbolInfoTick(_Symbol,q) && q.time_msc==s.ms && q.ask==s.ask && q.bid==s.bid;
}
void SendChecked(MqlTradeRequest &r) {
   if(!CanSend() || uncertain || Busy() || !CurrentQuote()) { Decision("blocked gate, pending or stale"); return; }
   if(r.position!=0 && !Own(r.position)) { Decision("ownership changed"); return; }
   if(!hedging && !r.position && PositionSelect(_Symbol)) { Decision("netting conflict"); return; }
   r.symbol=_Symbol; r.magic=Magic; r.deviation=DeviationPoints;
   if(r.action==TRADE_ACTION_DEAL) {
      long fill=SymbolInfoInteger(_Symbol,SYMBOL_FILLING_MODE);
      if((fill & SYMBOL_FILLING_FOK)!=0) r.type_filling=ORDER_FILLING_FOK;
      else if((fill & SYMBOL_FILLING_IOC)!=0) r.type_filling=ORDER_FILLING_IOC;
      else if(SymbolInfoInteger(_Symbol,SYMBOL_TRADE_EXEMODE)==SYMBOL_TRADE_EXECUTION_MARKET) {
         Decision("no fill mode"); return;
      } else r.type_filling=ORDER_FILLING_RETURN;
   }
   MqlTradeCheckResult check={};
   if(!OrderCheck(r,check) || check.retcode!=0 || check.margin_free<0) {
      Print("OrderCheck rejected ",check.retcode," ",check.comment); return;
   }
   MqlTradeResult result={};
   if(!CanSend() || !CurrentQuote() || Busy() || (r.position!=0 && !Own(r.position))
      || (!hedging && !r.position && PositionSelect(_Symbol))) {
      Decision("gate, ownership or quote changed"); return;
   }
   if(r.position && r.action==TRADE_ACTION_DEAL && PositionGetDouble(POSITION_VOLUME)!=r.volume) {
      Decision("position resized"); return;
   }
   bool sent=OrderSend(r,result);
   Print(ModelVersion," result seq=",s.seq," ms=",s.ms," sent=",sent," code=",result.retcode,
         " deal=",result.deal," price=",result.price," volume=",result.volume," ",result.comment);
   if(!sent || result.retcode!=TRADE_RETCODE_DONE) {
      Decision("request not fully confirmed");
      if(result.retcode==TRADE_RETCODE_PLACED || result.retcode==TRADE_RETCODE_TIMEOUT ||
         result.retcode==TRADE_RETCODE_CONNECTION || result.retcode==0) {
         uncertain=true; Decision("manual reconciliation required");
      }
   }
}
double StopPrice(bool buy,double raw) {
   return NormalizeDouble((buy?MathFloor(raw/tickSize):MathCeil(raw/tickSize))*tickSize,_Digits);
}
bool ValidStop(bool buy,double sl) {
   long stops,freeze;
   if(!SymbolInfoInteger(_Symbol,SYMBOL_TRADE_STOPS_LEVEL,stops) ||
      !SymbolInfoInteger(_Symbol,SYMBOL_TRADE_FREEZE_LEVEL,freeze)) return false;
   double gap=buy?s.bid-sl:sl-s.ask;
   return Positive(sl) && gap>=stops*_Point && gap>freeze*_Point;
}
// A server-side stop can flatten the position before OnTick sees the quote.
// Block all same-millisecond reentries when deal-to-quote order is ambiguous.
bool RecentExit() {
   datetime second=(datetime)(s.ms/1000);
   if(!HistorySelect(second,second+1)) return true;
   for(int i=HistoryDealsTotal()-1;i>=0;i--) {
      ulong ticket=HistoryDealGetTicket(i);
      if(!ticket) return true;
      if(HistoryDealGetInteger(ticket,DEAL_TIME_MSC)<s.ms ||
         HistoryDealGetString(ticket,DEAL_SYMBOL)!=_Symbol) continue;
      if(hedging && (ulong)HistoryDealGetInteger(ticket,DEAL_MAGIC)!=Magic) continue;
      long entry=HistoryDealGetInteger(ticket,DEAL_ENTRY);
      if(entry==DEAL_ENTRY_OUT || entry==DEAL_ENTRY_OUT_BY || entry==DEAL_ENTRY_INOUT) return true;
   }
   return false;
}
void Enter(bool buy,double riskUsed,double heldVolume) {
   if(Execution!=DryRun && RecentExit()) { Decision("recent exit or history unavailable"); return; }
   MqlDateTime tm;
   TimeToStruct((datetime)(s.ms/1000),tm);
   if((buy?!Longs:!Shorts) || tm.hour<StartHour || tm.hour>=EndHour ||
      s.ask-s.bid>SpreadPoints*_Point+1e-10) { Decision("entry filter"); return; }
   long mode=SymbolInfoInteger(_Symbol,SYMBOL_TRADE_MODE);
   long allowed=SymbolInfoInteger(_Symbol,SYMBOL_ORDER_MODE);
   if((mode!=SYMBOL_TRADE_MODE_FULL && mode!=(buy?SYMBOL_TRADE_MODE_LONGONLY:SYMBOL_TRADE_MODE_SHORTONLY)) ||
      !(allowed & SYMBOL_ORDER_MARKET) || !(allowed & SYMBOL_ORDER_SL)) { Decision("symbol restrictions"); return; }
   MqlTradeRequest r={};
   r.action=TRADE_ACTION_DEAL; r.type=buy?ORDER_TYPE_BUY:ORDER_TYPE_SELL;
   r.price=buy?s.ask:s.bid;
   r.sl=StopPrice(buy,r.price+(buy?-1:1)*StopPoints*_Point);
   if(!ValidStop(buy,r.sl)) { Decision("invalid stop"); return; }
   double vmin=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MIN),step=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_STEP);
   double vmax=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MAX),limit=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_LIMIT);
   if(limit>0) vmax=MathMin(vmax,limit-heldVolume);
   double loss,margin,budget=AccountInfoDouble(ACCOUNT_EQUITY)*RiskFraction-riskUsed;
   if(!Positive(budget) || !Positive(step) || !Positive(vmin) || vmax<vmin ||
      !OrderCalcProfit(r.type,_Symbol,vmin,r.price,r.sl,loss) || !Positive(-loss) || -loss>budget) {
      Decision("risk or minimum volume"); return;
   }
   r.volume=NormalizeDouble(MathFloor(MathMin(vmax,budget*vmin/(-loss))/step)*step,8);
   if(r.volume<vmin || r.volume>vmax || !OrderCalcProfit(r.type,_Symbol,r.volume,r.price,r.sl,loss)
      || !Positive(-loss) || -loss>budget || !OrderCalcMargin(r.type,_Symbol,r.volume,r.price,margin)
      || !MathIsValidNumber(margin) || margin<0 || margin>AccountInfoDouble(ACCOUNT_MARGIN_FREE)) {
      Decision("risk, volume or margin"); return;
   }
   Decision(buy?"buy":"sell");
   if(Execution!=DryRun) SendChecked(r);
}
void Manage(bool closed) {
   int legs=0;
   double used=0,volume=0;
   bool blocked=Busy();
   bool goLong=s.macro[0]>=EntryMacro;
   for(int i=PositionsTotal()-1;i>=0;i--) {
      ulong ticket=PositionGetTicket(i);
      if(!ticket) { blocked=true; continue; }
      if(PositionGetString(POSITION_SYMBOL)!=_Symbol) continue;
      if(!Own(ticket)) { blocked=true; continue; }
      legs++;
      bool buy=PositionGetInteger(POSITION_TYPE)==POSITION_TYPE_BUY;
      double open=PositionGetDouble(POSITION_PRICE_OPEN),sl=PositionGetDouble(POSITION_SL);
      double mark=buy?s.bid:s.ask,qty=PositionGetDouble(POSITION_VOLUME),profit;
      volume+=qty;
      MqlTradeRequest r={};
      r.position=ticket;
      if(!Positive(sl) || (buy?mark<=sl:mark>=sl) ||
         (closed && (s.macro[buy?0:1]<ExitMacro || s.mixed[1]>=ExitPullback))) {
         Decision("exit"); blocked=true;
         r.action=TRADE_ACTION_DEAL; r.volume=qty; r.price=mark;
         r.type=buy?ORDER_TYPE_SELL:ORDER_TYPE_BUY;
         if(Execution!=DryRun) SendChecked(r);
         continue;
      }
      if(buy!=goLong || !OrderCalcProfit(buy?ORDER_TYPE_BUY:ORDER_TYPE_SELL,_Symbol,qty,mark,sl,profit)
         || !MathIsValidNumber(profit)) blocked=true;
      else used+=MathMax(0.0,-profit);
      double next=StopPrice(buy,mark+(buy?-1:1)*TrailDistance*_Point);
      if((buy?mark-open:open-mark)>=TrailTrigger*_Point && (buy?next>sl:next<sl)
         && ValidStop(buy,next) && ValidStop(buy,sl)) {
         Decision("trail"); blocked=true;
         r.action=TRADE_ACTION_SLTP; r.sl=next; r.tp=PositionGetDouble(POSITION_TP);
         if(Execution!=DryRun) SendChecked(r);
      }
   }
   if(!closed) return;
   if(blocked || legs>=LegLimit || (!hedging && legs>0)) { Decision("entry blocked by exposure, ownership or management"); return; }
   if(!s.coarse.id || (!goLong && s.macro[1]<EntryMacro) || s.mixed[0]<EntryImpulse) { Decision("hold"); return; }
   Enter(goLong,used,volume);
}
