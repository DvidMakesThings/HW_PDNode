#!/usr/bin/env python3
"""Offline CSV measurement report generator. Python 3.10+, standard library only."""
import argparse
import csv
import hashlib
import html
import json
import math
import statistics as st
from datetime import datetime
from pathlib import Path

E = lambda s: html.escape(str(s), quote=True)

def fmt(x):
    return '—' if x is None else format(x, '.8g')

def number(s):
    try:
        x = float(str(s).strip().replace(',', '.'))
        return x if math.isfinite(x) else None
    except (ValueError, TypeError):
        return None

def time_value(s):
    n = number(s)
    if n is not None:
        return n
    t = datetime.fromisoformat(s.strip().replace('Z', '+00:00'))
    if t.tzinfo is None:
        return (t - datetime(1970, 1, 1)).total_seconds()
    return t.timestamp()

def read_source(spec, root):
    path = (root / spec['file']).resolve()
    with path.open(encoding=spec.get('encoding', 'utf-8-sig'), newline='') as f:
        for _ in range(spec.get('skip_rows', 0)):
            next(f)
        dialect = spec.get('delimiter')
        if dialect is None:
            sample = f.read(8192); f.seek(0)
            for _ in range(spec.get('skip_rows', 0)):
                next(f)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=',;\t').delimiter
            except csv.Error:
                dialect = ','
        reader = csv.DictReader(f, delimiter=dialect)
        col = spec['column']; tc = spec.get('time_column')
        if col not in (reader.fieldnames or []) or (tc and tc not in reader.fieldnames):
            raise ValueError(f'{path.name}: column not found; available: {reader.fieldnames}')
        points = []; origin = None; missing = 0; last = None; total = 0
        for i, row in enumerate(reader):
            total += 1
            try:
                x = time_value(row[tc]) if tc else float(i)
            except (ValueError, TypeError, AttributeError) as ex:
                raise ValueError(f'{path.name}: invalid time on data row {i+1}') from ex
            if origin is None: origin = x
            x -= origin
            if last is not None and x < last:
                raise ValueError(f'{path.name}: time decreases on data row {i+1}; split resets into separate files')
            last = x
            v = number(row[col])
            if v is None:
                missing += 1
            points.append((x, v))
    if not any(y is not None for x,y in points):
        raise ValueError(f'{path.name}: no numeric values in {col}')
    return points, {'File': str(spec['file']), 'Column': col, 'Time column': tc or 'Row index (zero-based)', 'Rows': total, 'Missing / nonnumeric': missing, 'SHA-256': hashlib.sha256(path.read_bytes()).hexdigest()}

def window(points, interval):
    if interval is None: return points[:]
    if len(interval)!=2 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in interval) or interval[0]>interval[1]:
        raise ValueError('window must contain two ordered finite numbers')
    return [(x,y) for x,y in points if interval[0] <= x <= interval[1]]

def stats(points):
    y=[v for _,v in points if v is not None]
    if not y: raise ValueError('No valid samples in selected evaluation or idle window')
    return {'Samples':len(y), 'Minimum':min(y), 'Maximum':max(y), 'Mean':st.mean(y), 'Peak-to-peak':max(y)-min(y), 'Std. dev. (sample)':st.stdev(y) if len(y)>1 else None}

def grid(data):
    return '<div class="env-grid">'+''.join(f'<div class="env-item"><div class="env-label">{E(k)}</div><div class="env-value">{E(v)}</div></div>' for k,v in data.items())+'</div>'

def table(headers, rows):
    return '<div class="table-scroll"><table><thead><tr>'+''.join(f'<th>{E(x)}</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{E(x)}</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>'

def chart(points, title, unit, xlabel, selected=None, limits=None, extra=None):
    # SVG charts preserve all valid samples; gaps are not interpolated.
    data=[(title,points,'var(--accent)')]
    if extra: data.append(extra)
    xs=[x for _,p,_ in data for x,y in p]
    ys=[y for _,p,_ in data for x,y in p if y is not None]
    if limits: ys += list(limits.values())
    if not xs or not ys: return ''
    xmin,xmax=min(xs),max(xs); ymin,ymax=min(ys),max(ys)
    if xmin==xmax: xmin-=0.5; xmax+=0.5
    margin=(ymax-ymin)*0.07 or max(abs(ymin)*0.01,0.01)
    ymin-=margin; ymax+=margin
    W,H=1000,310; L,R,T,B=90,25,25,48
    X=lambda x:L+(x-xmin)/(xmax-xmin)*(W-L-R)
    Y=lambda y:T+(ymax-y)/(ymax-ymin)*(H-T-B)
    svg=[f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{E(title)}" class="plot">']
    if selected:
        a,b=max(xmin,selected[0]),min(xmax,selected[1])
        if a<=b: svg.append(f'<rect x="{X(a):.2f}" y="{T}" width="{X(b)-X(a):.2f}" height="{H-T-B}" fill="var(--accent)" opacity=".08"/>')
    for i in range(6):
        v=ymin+(ymax-ymin)*i/5; y=Y(v)
        svg.append(f'<path d="M{L},{y:.2f} H{W-R}" stroke="var(--border)"/><text x="{L-9}" y="{y+4:.2f}" text-anchor="end">{E(fmt(v))}</text>')
    for i in range(7):
        v=xmin+(xmax-xmin)*i/6; x=X(v)
        svg.append(f'<path d="M{x:.2f},{T} V{H-B}" stroke="var(--border)"/><text x="{x:.2f}" y="{H-B+18}" text-anchor="middle">{E(fmt(v))}</text>')
    for k,v in (limits or {}).items():
        y=Y(v); svg.append(f'<path d="M{L},{y:.2f} H{W-R}" stroke="var(--red)" stroke-dasharray="6 4"/><text x="{W-R-3}" y="{y-5:.2f}" text-anchor="end">{E(k)} {E(fmt(v))}</text>')
    for label,p,color in data:
        seg=[]; prev=False
        for x,y in p:
            if y is None: prev=False; continue
            seg.append(f'{"L" if prev else "M"}{X(x):.2f},{Y(y):.2f}'); prev=True
        svg.append(f'<path d="{" ".join(seg)}" stroke="{color}" fill="none" stroke-width="1.7" vector-effect="non-scaling-stroke"/>')
        if len(p)<=1000:
            for x,y in p:
                if y is not None: svg.append(f'<circle cx="{X(x):.2f}" cy="{Y(y):.2f}" r="2" fill="{color}"><title>{E(label)}: {E(fmt(y))} {E(unit)}; {E(fmt(x))}</title></circle>')
    svg.append(f'<text x="{(L+W-R)/2}" y="{H-5}" text-anchor="middle">{E(xlabel)}</text><text x="17" y="{(T+H-B)/2}" transform="rotate(-90 17 {(T+H-B)/2})" text-anchor="middle">{E(unit)}</text></svg>')
    legend=' · '.join(E(a) for a,_,_ in data)
    return f'<div class="chart-block"><h4>{E(title)}</h4><div class="chart-key">{legend}'+(' · Shaded: evaluation window' if selected else '')+'</div>'+''.join(svg)+'</div>'

def evaluate(spec, root):
    raw, meta=read_source(spec,root); unit=spec.get('unit',''); name=spec['name']; axis='Elapsed time (s)' if spec.get('time_column') else 'Sample index'
    scale=spec.get('scale',1.0)
    if not isinstance(scale,(int,float)) or not math.isfinite(scale) or scale==0: raise ValueError('scale must be finite and nonzero')
    raw=[(x,y*scale if y is not None else None) for x,y in raw]
    corrected=raw; idle_info=None; idle_meta=None; idle_points=None
    if 'idle' in spec:
        idle=spec['idle']
        if 'file' in idle:
            idle_spec={**{k:v for k,v in spec.items() if k in ('column','time_column','encoding','delimiter','skip_rows')},**idle}
            idle_points,idle_meta=read_source(idle_spec,root)
            idle_scale=idle.get('scale',scale)
            if not isinstance(idle_scale,(float,int)) or not math.isfinite(idle_scale) or idle_scale==0: raise ValueError('idle scale must be finite and nonzero')
            idle_points=[(x,y*idle_scale if y is not None else None) for x,y in idle_points]
        else:
            if 'window' not in idle: raise ValueError('Idle window is required when using the measurement file')
            idle_points=raw
        idle_points=window(idle_points,idle.get('window'))
        idle_info=stats(idle_points); offset=idle_info['Mean']
        corrected=[(x,y-offset if y is not None else None) for x,y in raw]
    selected=window(corrected,spec.get('window')); s=stats(selected)
    bounds=spec.get('limits',{}); invalid=set(bounds)-{'min','max'}
    if invalid or any(not isinstance(v,(int,float)) or not math.isfinite(v) for v in bounds.values()) or ('min' in bounds and 'max' in bounds and bounds['min']>bounds['max']): raise ValueError('limits must be finite min/max, min <= max')
    bad=sum(1 for _,y in selected if y is not None and (('min' in bounds and y<bounds['min']) or ('max' in bounds and y>bounds['max'])))
    missing=sum(y is None for _,y in selected)
    status='FAIL' if bounds and bad else 'NOT EVALUATED' if not bounds or missing else 'PASS'
    kind={'PASS':'pass','FAIL':'fail','NOT EVALUATED':'unknown'}[status]
    result=grid({'Evaluation window':str(spec.get('window','All samples')), 'Axis':axis,'Unit':unit,'Scale':scale,'Limits':str(bounds) if bounds else 'Not specified','Outside limits':bad if bounds else 'Not evaluated','Missing in window':missing})
    allstats=stats(corrected)
    result+=table(['Statistic','Full capture','Evaluation window','Unit'],[(k,fmt(allstats[k]),fmt(s[k]),'' if k=='Samples' else unit) for k in s])
    if idle_info:
        result+='<div class="chart-block"><h4>Idle current correction</h4><p>Corrected current = measured current − mean idle current.</p>'+grid({'Idle mean subtracted':f'{fmt(idle_info["Mean"])} {unit}','Idle window':str(spec['idle'].get('window','All samples')),'Idle source':spec['idle'].get('file',spec['file']),'Idle samples':idle_info['Samples'],'Idle standard deviation':f'{fmt(idle_info["Std. dev. (sample)"])} {unit}'})
        if idle_meta: result+=grid(idle_meta)
        result+='</div>'
        result+=chart(raw,'Measured and corrected current',unit,axis,spec.get('window'),extra=('Corrected current',corrected,'var(--purple)'))
    else: result+=chart(corrected,'Full capture',unit,axis,spec.get('window'))
    result+=chart(selected,'Evaluation window',unit,axis,limits=bounds)
    result+='<details class="desc-card"><summary>Source traceability</summary><div class="step-content">'+grid(meta)+'</div></details>'
    result+='<details class="desc-card"><summary>Raw measurement data</summary><div class="step-content raw-table">'+table([axis,'Measured ('+unit+')','Corrected ('+unit+')'] if idle_info else [axis,'Measured ('+unit+')'],[(fmt(x),fmt(y),fmt(z)) if idle_info else (fmt(x),fmt(y)) for (x,y),(_,z) in zip(raw,corrected)])+'</div></details>'
    card=f'<details class="step-card" open><summary><div class="step-header"><div class="step-name"><span class="step-title">{E(name)}</span><span class="step-got-expected">Mean: {E(fmt(s["Mean"]))} {E(unit)} · {s["Samples"]} samples</span></div><div class="step-right"><span class="badge {kind}">{status}</span></div></div></summary><div class="step-content">{result}</div></details>'
    return status, card

def generate(config, root):
    title=config.get('title','Measurement Report'); series=config['measurements']
    if not series: raise ValueError('At least one measurement is required')
    results=[evaluate(s,root) for s in series]; statuses=[s for s,_ in results]
    overall='FAIL' if 'FAIL' in statuses else 'PASS' if all(s=='PASS' for s in statuses) else 'NOT EVALUATED'
    kind={'PASS':'pass','FAIL':'fail','NOT EVALUATED':'unknown'}[overall]
    summary=''.join(f'<div class="stat-item {cls}"><div class="stat-value">{count}</div><div class="stat-label">{label}</div></div>' for cls,label,count in [('pass','Passed',statuses.count('PASS')),('fail','Failed',statuses.count('FAIL')),('unknown','Not evaluated',statuses.count('NOT EVALUATED')),('total','Measurements',len(statuses))])
    progress=''.join(f'<div class="seg-{k}" style="width:{100*statuses.count(s)/len(statuses):.6f}%"></div>' for k,s in [('pass','PASS'),('fail','FAIL'),('unknown','NOT EVALUATED')])
    css=Path(__file__).with_name('report.css').read_text(encoding='utf-8')
    css+='\n.plot{width:100%;height:auto;display:block}.plot text{fill:var(--text-secondary);font-family:var(--font-mono);font-size:11px}.table-scroll{overflow-x:auto}.raw-table{max-height:420px;overflow:auto}.chart-key{font-size:12px;color:var(--text-muted)}.step-content .env-grid{margin:8px 0 16px}.step-content table{margin-bottom:14px}.step-content p{font-size:13px}.report-header h1{overflow-wrap:anywhere}@media(max-width:600px){main,.header-inner{padding:16px}.env-grid{grid-template-columns:1fr}.step-header .step-name .step-got-expected{white-space:normal}.step-header{gap:8px}}'
    generated=datetime.now().astimezone().isoformat(timespec='seconds')
    metadata={'Report generated':generated,**config.get('metadata',{})}
    desc=f'<details class="desc-card" open><summary>Test description</summary><div class="desc-content">{E(config["description"])}</div></details>' if config.get('description') else ''
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{E(title)} — {overall}</title><style>{css}</style></head><body><div class="report-header"><div class="header-inner"><div class="header-left"><h1>{E(title)}</h1><div class="header-subtitle">CSV Measurement Report</div></div><div class="header-right"><div class="overall-badge {kind}">{overall}</div><button class="theme-toggle" onclick="document.body.classList.toggle('dark')">Theme</button></div></div></div><main><div class="dashboard"><div class="stats-card"><div class="stat-row">{summary}</div><div class="progress-bar">{progress}</div></div><div class="env-card">{grid(metadata)}</div></div>{desc}<section><h3>Measurement results</h3>{''.join(c for _,c in results)}</section></main><footer class="report-footer">CSV Report Generator · All statistics use valid numeric samples only. Limits are inclusive and apply to the selected window only. Missing samples prevent PASS.</footer></body></html>'''

def main():
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('config',type=Path); ap.add_argument('-o','--output',type=Path); args=ap.parse_args()
    try:
        config=json.loads(args.config.read_text(encoding='utf-8-sig')); out=args.output or args.config.with_suffix('.html')
        if out.resolve()==args.config.resolve(): raise ValueError('Output cannot overwrite configuration')
        report=generate(config,args.config.resolve().parent); out.write_text(report,encoding='utf-8'); print(out.resolve())
    except (OSError,ValueError,KeyError,TypeError,StopIteration) as e: ap.exit(1,f'Error: {e}\n')

if __name__=='__main__': main()
