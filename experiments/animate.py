#!/usr/bin/env python3
"""
Renders an mp4 of the algorithm compressing a short sentence.
Needs matplotlib, numpy and ffmpeg.  Usage: python animate.py [out.mp4]
"""
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.animation import FuncAnimation, FFMpegWriter
from collections import Counter
import numpy as np

INPUT = "the fox jumps over the lazy dog. the quick fox and the dog are friends. the fox is quick."
SEQ   = list(INPUT.encode())

BG="#0f1117"; FG="#e8e6df"; ACCENT="#f0a500"
HIGHLIGHT="#e05a5a"; REPLACED="#5ac8e0"; NEUTRAL="#2a2d3a"; DIM="#444760"; SYM_BG="#1a3a4a"
CELL_W=0.50; CELL_H=0.50; MAX_COLS=46

def seq_label(v):
    if v>=256: return f"#{v-256}"
    c=chr(v)
    if c==' ': return '·'
    return c if c.isprintable() else f'{v:02x}'

def find_best(seq):
    c=Counter(zip(seq,seq[1:]))
    if not c: return None,0
    b=max(c,key=c.get); return b,c[b]

def apply_one(seq,bigram,sym):
    out,i=[],0
    while i<len(seq):
        if i<len(seq)-1 and seq[i]==bigram[0] and seq[i+1]==bigram[1]:
            out.append(sym); i+=2
        else:
            out.append(seq[i]); i+=1
    return out

class S:
    def __init__(self,seq,bigram,count,sym,phase,rules,rnd):
        self.seq=list(seq); self.bigram=bigram; self.count=count
        self.sym=sym; self.phase=phase; self.rules=list(rules); self.rnd=rnd

states=[]; rules=[]; seq=list(SEQ); next_s=256

for rnd in range(12):
    bigram,count=find_best(seq)
    if not bigram or count<2:
        states.append(S(seq,None,0,None,'done',rules,rnd)); break
    states.append(S(seq,bigram,count,None,'scan',rules,rnd))
    states.append(S(seq,bigram,count,None,'highlight',rules,rnd))
    sym=next_s; next_s+=1
    new_seq=apply_one(seq,bigram,sym)
    rules.append((bigram,sym))
    states.append(S(new_seq,bigram,count,sym,'replace',rules,rnd))
    seq=new_seq

states.append(S(seq,None,0,None,'done',rules,12))

fig=plt.figure(figsize=(16,9),facecolor=BG)
ax_seq =fig.add_axes([0.01,0.32,0.72,0.60])
ax_bar =fig.add_axes([0.01,0.05,0.72,0.22])
ax_dict=fig.add_axes([0.75,0.05,0.23,0.88])
for ax in [ax_seq,ax_bar,ax_dict]:
    ax.set_facecolor(BG); ax.set_xticks([]); ax.set_yticks([])
    for sp in ax.spines.values(): sp.set_visible(False)

fig.text(0.38,0.975,"BitPair — Re-Pair compression (byte mode)",
         color=FG,fontsize=14,fontweight='bold',ha='center',va='top',fontfamily='monospace')
ph_tx=fig.text(0.38,0.945,"",color=ACCENT,fontsize=10,ha='center',va='top',fontfamily='monospace')
st_tx=fig.text(0.38,0.918,"",color=DIM,fontsize=9,ha='center',va='top',fontfamily='monospace')

def render(si):
    s=states[si]; seq=s.seq; bigram=s.bigram; phase=s.phase
    for ax in [ax_seq,ax_bar,ax_dict]:
        ax.cla(); ax.set_facecolor(BG); ax.set_xticks([]); ax.set_yticks([])
        for sp in ax.spines.values(): sp.set_visible(False)

    mp=set(); ms=set()
    if bigram:
        i=0
        while i<len(seq)-1:
            if seq[i]==bigram[0] and seq[i+1]==bigram[1]: mp.add(i);ms.add(i+1);i+=2
            else: i+=1

    n=len(seq); rows=(n+MAX_COLS-1)//MAX_COLS
    ax_seq.set_xlim(-0.2,MAX_COLS*CELL_W+0.2)
    ax_seq.set_ylim(-rows*CELL_H-0.15,0.55)

    for i,v in enumerate(seq):
        col=i%MAX_COLS; row=i//MAX_COLS
        x=col*CELL_W; y=-row*CELL_H; lbl=seq_label(v)
        if phase=='highlight' and i in mp: fc,tc,ew=HIGHLIGHT,"#fff",1.5
        elif phase=='highlight' and i in ms: fc,tc,ew="#a03030","#fff",1.5
        elif phase=='replace' and v==s.sym: fc,tc,ew=REPLACED,"#0a1a22",1.5
        elif v>=256: fc,tc,ew=SYM_BG,REPLACED,0.5
        else: fc,tc,ew=NEUTRAL,FG,0.4
        ec=HIGHLIGHT if (phase=='highlight' and i in (mp|ms)) else (REPLACED if (phase=='replace' and v==s.sym) else DIM)
        ax_seq.add_patch(mpatches.FancyBboxPatch(
            (x+0.02,y-CELL_H+0.04),CELL_W-0.04,CELL_H-0.07,
            boxstyle="round,pad=0.02",facecolor=fc,edgecolor=ec,linewidth=ew))
        ax_seq.text(x+CELL_W/2,y-CELL_H/2,lbl,color=tc,fontsize=7,
                    ha='center',va='center',fontfamily='monospace',
                    fontweight='bold' if v>=256 or ew>1 else 'normal')

    pct=(1-n/len(SEQ))*100
    ax_seq.set_title(f"Body   {len(SEQ)} → {n} symbols  (−{pct:.1f}%)",
                     color=FG,fontsize=9.5,pad=5,loc='left',fontfamily='monospace')

    counts=Counter(zip(seq,seq[1:]))
    top=counts.most_common(16)
    if top:
        labels=[f"{seq_label(a)}{seq_label(b)}" for (a,b),_ in top]
        vals=[c for _,c in top]
        cols=[HIGHLIGHT if bigram and (a,b)==bigram else ACCENT for (a,b),_ in top]
        xs=np.arange(len(labels))
        ax_bar.bar(xs,vals,color=cols,width=0.65,zorder=2,alpha=0.9)
        ax_bar.set_xticks(xs)
        ax_bar.set_xticklabels(labels,color=FG,fontsize=8.5,fontfamily='monospace')
        ax_bar.tick_params(colors=FG,length=0); ax_bar.yaxis.set_visible(False)
        ax_bar.set_ylim(0,max(vals)*1.3)
        for x,v in zip(xs,vals):
            ax_bar.text(x,v+0.2,str(v),color=FG,fontsize=7.5,
                        ha='center',va='bottom',fontfamily='monospace')
    ax_bar.set_title("Top bigrams",color=FG,fontsize=9.5,pad=4,loc='left',fontfamily='monospace')

    ax_dict.set_xlim(0,1); ax_dict.set_ylim(0,1)
    ax_dict.text(0.06,0.97,"Dictionary",color=FG,fontsize=10,fontweight='bold',
                 va='top',fontfamily='monospace')
    ax_dict.text(0.06,0.925,"sym  ←  pair",color=DIM,fontsize=8,va='top',fontfamily='monospace')
    ax_dict.axhline(0.910,color=DIM,linewidth=0.5,xmin=0.04,xmax=0.96)

    for ri,(bg,sym) in enumerate(reversed(s.rules)):
        if ri>=16: break
        yy=0.885-ri*0.053; is_new=(sym==s.sym)
        color=REPLACED if is_new else (FG if ri<5 else DIM)
        a,b=seq_label(bg[0]),seq_label(bg[1])
        if is_new:
            ax_dict.add_patch(mpatches.FancyBboxPatch(
                (0.03,yy-0.022),0.93,0.044,
                boxstyle="round,pad=0.005",
                facecolor=SYM_BG,edgecolor=REPLACED,linewidth=0.8,alpha=0.7))
        ax_dict.text(0.08,yy,f"#{sym-256:<3}  {a}{b}",
                     color=color,fontsize=9,va='center',fontfamily='monospace',
                     fontweight='bold' if is_new else 'normal')

    ax_dict.text(0.06,0.04,f"{len(s.rules)} regras  ·  {len(s.rules)*6}B raw",
                 color=DIM,fontsize=7.5,va='bottom',fontfamily='monospace')

    rnd=s.rnd+1
    if phase=='scan' and bigram:
        ph_tx.set_text(f"Round {rnd} — a contar bigrams..."); ph_tx.set_color(FG)
    elif phase=='highlight' and bigram:
        a,b=seq_label(bigram[0]),seq_label(bigram[1])
        ph_tx.set_text(f"Round {rnd} — par mais frequente: '{a}{b}'  ×{s.count}"); ph_tx.set_color(HIGHLIGHT)
    elif phase=='replace':
        a,b=seq_label(bigram[0]),seq_label(bigram[1])
        ph_tx.set_text(f"Round {rnd} — '{a}{b}' → #{s.sym-256}  |  body: {n} symbols"); ph_tx.set_color(REPLACED)
    elif phase=='done':
        ph_tx.set_text(f"Done — {len(s.rules)} replacements applied"); ph_tx.set_color(ACCENT)

    saved=(1-len(seq)/len(SEQ))*100
    st_tx.set_text(f"original: {len(SEQ)}B   body: {len(seq)} symbols   "
                   f"dict: {len(s.rules)*6}B raw   body reduction: {saved:.1f}%")

PAUSE={'scan':5,'highlight':9,'replace':12,'done':18}
frame_seq=[]
for i,st in enumerate(states):
    frame_seq+=[i]*PAUSE.get(st.phase,6)

print(f"States: {len(states)}  Frames: {len(frame_seq)}  (~{len(frame_seq)/10:.0f}s of video)")

ani=FuncAnimation(fig,render,frames=frame_seq,interval=100,blit=False,repeat=False)
writer=FFMpegWriter(fps=10,bitrate=2400,
                    extra_args=['-vcodec','libx264','-pix_fmt','yuv420p','-preset','fast','-crf','22'])
import sys
out=sys.argv[1] if len(sys.argv)>1 else "bitpair.mp4"

print("Rendering...")
ani.save(out,writer=writer,dpi=120)
print(f"Saved → {out}")
