// One signed sequence, two independent frozen stopping rules.
enum ThresholdMode { Reference, Bounded };
input ThresholdMode FineMode=Reference;
input double FineL=32;
input double FineQ=0.5;
input double FineWL=0.05;
input double FineWQ=0.05;
input double FineB=16;
input double FineRho=0.5;
input ThresholdMode CoarseMode=Reference;
input double CoarseL=128;
input double CoarseQ=0.5;
input double CoarseWL=0.05;
input double CoarseWQ=0.05;
input double CoarseB=16;
input double CoarseRho=0.5;

struct Builder {
   double length,q,wl,wq,base,rho,limit,o,h,l;
   int mode;
   long id,first,start,plus,minus;
};
struct State {
   long ms,seq;
   int ordinal,sign;
   double mid,bid,ask;
   Builder fine,coarse;
   double macro[3],prior[3],conditional[3][3],evidence[3],provisional[3],mixed[3];
   bool observed;
};
State s;
bool Positive(double x) { return MathIsValidNumber(x) && x>0; }
bool Probability(double x) { return MathIsValidNumber(x) && x>=0 && x<=1; }

bool Seed(Builder &b,ThresholdMode mode,double length,double q,double wl,double wq,double base,double rho) {
   b.mode=mode; b.length=length; b.q=q; b.wl=wl; b.wq=wq; b.base=base; b.rho=rho;
   return Positive(length) && Probability(q) && Positive(wl) && wl<=1 && Positive(wq) && wq<=1
      && (mode==Reference || (mode==Bounded && Positive(base) && Probability(rho) && rho>=0.5 && rho<=0.95));
}
void BeginInterval() {
   s.observed=false;
   for(int i=0;i<3;i++) {
      s.prior[i]=(1-3*MacroAlpha)*s.macro[i]+MacroAlpha;
      s.evidence[i]=0;
      for(int j=0;j<3;j++) s.conditional[i][j]=Starts[i][j];
   }
}
bool InitializeModel() {
   ZeroMemory(s);
   if(!Positive(MacroAlpha) || MacroAlpha>=1.0/3 || !Positive(ChildAlpha) || ChildAlpha>=1.0/3 ||
      !Positive(MacroBeta) || !Positive(ChildBeta) || CutoffMs<0 || ModelVersion=="") return false;
   for(int i=0;i<3;i++) {
      s.macro[i]=1.0/3;
      double sum=0;
      for(int j=0;j<3;j++) {
         if(!Positive(Starts[i][j])) return false;
         sum+=Starts[i][j];
         for(int k=0;k<4;k++) {
            if(!MathIsValidNumber(Parent[i][k]) || !MathIsValidNumber(Children[i][j][k])) return false;
            if(k%2==1 && (Parent[i][k]<=0 || Children[i][j][k]<=0)) return false;
         }
      }
      if(MathAbs(sum-1)>1e-9) return false;
   }
   BeginInterval();
   return Seed(s.fine,FineMode,FineL,FineQ,FineWL,FineWQ,FineB,FineRho)
       && Seed(s.coarse,CoarseMode,CoarseL,CoarseQ,CoarseWL,CoarseWQ,CoarseB,CoarseRho);
}
// log t_5 density with scale (not standard deviation).
double Student(double x,double mu,double scale) {
   double delta=MathAbs(x-mu);
   double z=delta>0 ? MathLog(delta)-MathLog(scale)-0.5*MathLog(5.0) : -1000;
   return -0.9686195890547241-MathLog(scale)-3*(2*MathMax(0.0,z)+MathLog(1+MathExp(-2*MathAbs(z))));
}
double NormalizeLog(double &a[]) {
   double peak=MathMax(a[0],MathMax(a[1],a[2])),total=0;
   for(int i=0;i<3;i++) { a[i]=MathExp(a[i]-peak); total+=a[i]; }
   for(int i=0;i<3;i++) a[i]/=total;
   return peak+MathLog(total);
}
string Triple(double &a[]) { return StringFormat("%.16g,%.16g,%.16g",a[0],a[1],a[2]); }
void Observe(bool coarse,double r,double d) {
   double z[3],scores[3];
   for(int i=0;i<3;i++) {
      if(!coarse) {
         for(int j=0;j<3;j++) {
            double p=s.conditional[i][j];
            if(s.observed) p=(1-3*ChildAlpha)*p+ChildAlpha;
            z[j]=MathLog(p)+ChildBeta*(Student(r,Children[i][j][0],Children[i][j][1])
                                    +Student(d,Children[i][j][2],Children[i][j][3]));
         }
         s.evidence[i]+=NormalizeLog(z);
         for(int j=0;j<3;j++) s.conditional[i][j]=z[j];
      }
      s.provisional[i]=MathLog(s.prior[i])+s.evidence[i];
      scores[i]=s.provisional[i];
      if(coarse) scores[i]+=MacroBeta*(Student(r,Parent[i][0],Parent[i][1])+Student(d,Parent[i][2],Parent[i][3]));
   }
   s.observed=true;
   NormalizeLog(s.provisional);
   for(int j=0;j<3;j++) {
      s.mixed[j]=0;
      for(int i=0;i<3;i++) s.mixed[j]+=s.provisional[i]*s.conditional[i][j];
      if(coarse) s.macro[j]=scores[j];
   }
   if(coarse) NormalizeLog(s.macro);
   Print(ModelVersion," belief seq=",s.seq," ms=",s.ms," finalized=",coarse," macro=",Triple(s.macro),
      " provisional=",Triple(s.provisional)," child=",Triple(s.mixed)," scores=",Triple(scores)," evidence=",Triple(s.evidence));
   // Retain the just-closed mixed output for the decision on this tick.
   if(coarse) BeginInterval();
}
bool Push(Builder &b,bool coarse) {
   if(b.plus+b.minus==0) {
      b.first=s.seq; b.start=s.ms; b.o=s.mid; b.h=s.mid; b.l=s.mid;
      double side=MathMax(b.q,1-b.q);
      b.limit=b.length*side;
      if(b.mode==Bounded)
         b.limit=MathMax(0.5*b.base,MathMin(2.5*b.base,b.length*MathMax(b.rho,MathMin(0.95,side))));
   }
   if(s.sign>0) b.plus++; else b.minus++;
   b.h=MathMax(b.h,s.mid); b.l=MathMin(b.l,s.mid);
   if(MathMax(b.plus,b.minus)<b.limit) return false;
   b.id++;
   long n=b.plus+b.minus;
   double duration=(s.ms-b.start)/1000.0;
   PrintFormat("%s bar,%s,%I64d,%I64d,%I64d,%I64d,%I64d,%.16g,%.16g,%.16g,%.16g,%.3f,%I64d,%I64d,%I64d,%.17g",
      ModelVersion,coarse?"coarse":"fine",b.id,b.first,s.seq,b.start,s.ms,b.o,b.h,b.l,s.mid,duration,n,b.plus,b.minus,b.limit);
   Observe(coarse,MathLog(s.mid/b.o),MathLog(MathMax(duration,0.001)));
   b.length=(1-b.wl)*b.length+b.wl*n;
   b.q=(1-b.wq)*b.q+b.wq*((double)b.plus/n);
   b.plus=0; b.minus=0;
   return true;
}
