import sys, plistlib, glob
root="/Applications/Logic Pro.app/Contents/Resources/Step Sequencer Settings/Patterns"
name=sys.argv[1]
f=[p for p in glob.glob(root+"/**/*.pattern",recursive=True) if p.endswith("/"+name+".pattern")][0]
d=plistlib.load(open(f,"rb"))
def short(x):
    if isinstance(x,dict): return {k.replace("kStepSequence","").replace("kStepSequencer","").replace("Key",""):short(v) for k,v in x.items()}
    if isinstance(x,list): return [short(v) for v in x]
    if isinstance(x,int) and x>2**32: return f"{x>>32}<<32+{x&0xffffffff}"
    return x
seq=d["kSessionDataKey"]["kSequenceDataKey"]
top={k:v for k,v in seq.items() if k!="kStepSequenceRowsKey"}
print("SEQ",short(top))
print("SESSION other", [k for k in d["kSessionDataKey"] if k!="kSequenceDataKey"], [k for k in d if k!="kSessionDataKey"])
for i,r in enumerate(seq["kStepSequenceRowsKey"]):
    rr={k:v for k,v in r.items() if k!="kStepSequenceStepsKey"}
    print(f"ROW {i}",short(rr))
    for j,s in enumerate(r.get("kStepSequenceStepsKey",[])):
        ss=short(s)
        if ss.get("StepEnabled") or len(sys.argv)>2: print(f"   {j:2d}",ss)
