import sys, diff3, pv2 as P
names = ["Running Wild Bass","Rising High","Back Again","Galloping Chordal Figures","In Constant Motion","Hope For Renewal","Turning Point Ostinato"]
for n in names:
    p = P.resolve_pattern(n)
    km = P.key_move(p, "A major")
    o, l, a1, b1, a2, b2 = diff3.compare(n, key="A major", exports="exportsA")
    b1 = [e for e in b1 if e[0] < 16*960]
    b2 = [e for e in b2 if e[0] <= 16*960 + 2 and not (e[1]==57 and e[0]>=32*960)]
    print(f"{n:28} scale={p.scale_name} root={p.scale_root} mode={p.scale_mode_id} move={km[:2]}  ours {o} logic {l} on {len(a1)}/{len(b1)} off {len(a2)}/{len(b2)}")
    if a1 or b1:
        print("  ours ", sorted(a1)[:8]); print("  logic", sorted(b1)[:8])
