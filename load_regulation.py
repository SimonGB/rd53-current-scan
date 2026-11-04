"""Open-loop gate sweep using an existing fixed DUT supply setting."""
import ast,csv,json,math,threading
from pathlib import Path
from datetime import datetime,timezone
from argparse import Namespace
import numpy as np
from mapping import validate_profile
from board_setup import active_profile

def formula(text,value):
    tree=ast.parse(text,mode='eval')
    if len(list(ast.walk(tree)))>50:raise ValueError('Formula too long')
    def calc(n):
        if isinstance(n,ast.Expression):return calc(n.body)
        if isinstance(n,ast.Constant) and type(n.value) in (int,float):return n.value
        if isinstance(n,ast.Name) and n.id=='VM4':return value
        if isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.UAdd,ast.USub)):return calc(n.operand)*(1 if isinstance(n.op,ast.UAdd) else -1)
        if isinstance(n,ast.BinOp):
            a,b=calc(n.left),calc(n.right)
            if isinstance(n.op,ast.Add):return a+b
            if isinstance(n.op,ast.Sub):return a-b
            if isinstance(n.op,ast.Mult):return a*b
            if isinstance(n.op,ast.Div):return a/b
        raise ValueError('Use VM4, numbers, parentheses, + - * / only')
    result=float(calc(tree))
    if not math.isfinite(result):raise ValueError('Non-finite load conversion')
    return result

def validate(s,p):
    p=validate_profile(active_profile(p))
    for k in ('stop','step','gate_limit','gate_current','gate_resistor_w','max_load','max_power','settle','sample_rate','capture_time'):
        if not math.isfinite(s[k]) or s[k]<=0:raise ValueError(k+' must be positive and finite')
    if not 0<=s['start']<=s['stop']<=s['gate_limit']<=5:raise ValueError('Require 0 ≤ start ≤ stop ≤ gate ceiling ≤ 5 V')
    if s['channel']==s['gate_channel']:raise ValueError('Gate and DUT channels must differ')
    if s['gate_channel'] not in (1,2,3,4) or s['channel'] not in (1,2,3,4):raise ValueError('Invalid Hameg channel')
    if s['stop']**2/50>s['gate_resistor_w']:raise ValueError('Gate sweep exceeds configured 50 ohm resistor power')
    if s['stop']/50>s['gate_current']:raise ValueError('Gate current limit too small for the 50 ohm resistor')
    if s['gate_current']>.1:raise ValueError('Gate channel limited to 100 mA')
    if not math.isfinite(s['min_vout']) or s['min_vout']<0:raise ValueError('Invalid Vout threshold')
    if (s['stop']-s['start'])/s['step']>10000:raise ValueError('Too many points')
    maps={m['channel']:m for m in p['mappings']}
    if s['vm4'] not in maps or s['vout'] not in maps or s['vm4']==s['vout']:raise ValueError('Select distinct VM4 and Vout inputs')
    if maps[s['vm4']]['board']!=maps[s['vout']]['board']:raise ValueError('VM4 and Vout must belong to the same board')
    if not s['name'] or Path(s['name']).name!=s['name'] or s['name'] in ('.','..'):raise ValueError('Invalid run name')
    if s['sample_rate']*s['capture_time']>2_000_000:raise ValueError('Capture exceeds two million samples')
    formula(s['formula'],0)
    return p

def plot(rows,out):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    fig=Figure();FigureCanvasAgg(fig);ax=fig.subplots()
    for direction in ('up','down'):
        rr=[r for r in rows if r['direction']==direction]
        if rr:ax.plot([r['Iload_A']*1000 for r in rr],[r['Vout_V'] for r in rr],label=direction)
    ax.set(xlabel='Measured load current [mA]',ylabel='Vout [V]');ax.grid();ax.legend();fig.tight_layout();fig.savefig(out/'load_regulation.png');fig.savefig(out/'load_regulation.pdf')

def run(s,p,cancel=None,on_point=None,gate=None,reader=None):
    p=validate(s,p);cancel=cancel or threading.Event();rows=[];armed=False;errors=[]
    out=Path(s.get('output','results'))/s['name']/('load_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ'));out.mkdir(parents=True)
    meta={'measurement':'load_regulation','settings':s,'profile':p,'status':'initializing'}
    try:
        if not s['simulate']:
            if reader is None:
                if p['backend']=='pico':
                    from station import MappedPico
                    reader=MappedPico(Namespace(resolution=12,sample_rate=s['sample_rate'],capture_time=s['capture_time']),p['mappings'])
                else:
                    from venelin import Venelin
                    a=p['adc'];reader=Venelin(a['root'],a['config'],a['data'],[m['channel'] for m in p['mappings']],s['sample_rate'],s['capture_time'],cancel)
            reader.connect()
            if hasattr(reader,'profiles'):
                if reader.profiles[s['vm4']]['kind']!='dV':raise ValueError('M4 requires a differential VOLTAGE input')
                if reader.profiles[s['vout']]['kind']=='I':raise ValueError('Vout requires a voltage input')
            if hasattr(reader,'preflight'):reader.preflight()
            if gate is None:
                from startup_waveform import HamegStartup
                gate=HamegStartup(dict(port=s['port'],channel=s['gate_channel']))
            gate.connect();d=gate.device
            d.select_channel(s['channel'])
            dut_on=int(d.query('OUTP:GEN?')) and int(d.query('OUTP:SEL?'))
            d.select_channel(s['gate_channel'])
            if not dut_on:raise ValueError('Enable and stabilize the DUT supply first')
            if cancel.is_set():raise InterruptedError('Stopped')
            armed=True;gate.prepare(s['gate_current'],0);gate.on()
        points=np.arange(s['start'],s['stop']+s['step']*1e-6,s['step']).tolist()
        seq=[('up',v) for v in points]+([('down',v) for v in reversed(points)] if s['reverse'] else [])
        with (out/'measurements.csv').open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=['direction','gate_set_V','VM4_V','Iload_A','Vout_V','load_power_W','mapped_means_json']);w.writeheader()
            for direction,v in seq:
                if cancel.is_set():raise InterruptedError('Stopped')
                if gate:gate.device.set_voltage(v)
                if cancel.wait(.001 if s['simulate'] else s['settle']):raise InterruptedError('Stopped')
                if s['simulate']:means={s['vm4']:max(0,v-1.2)*.005,s['vout']:1.2}
                else:
                    cap=reader.capture();means={ch:float(np.mean(a)) for ch,a in cap.items()}
                if not all(math.isfinite(v) for v in means.values()):raise ValueError('Invalid measurement')
                current=formula(s['formula'],means[s['vm4']]);vout=means[s['vout']];power=max(0,current)*max(0,vout)
                r=dict(direction=direction,gate_set_V=v,VM4_V=means[s['vm4']],Iload_A=current,Vout_V=vout,load_power_W=power,mapped_means_json=json.dumps(means));rows.append(r);w.writerow(r);f.flush()
                if on_point:on_point(r,len(seq))
                if current<-.001 or current>s['max_load'] or power>s['max_power'] or vout<s['min_vout']:raise RuntimeError('Measured load current, power or Vout exceeded configured limits')
        meta['status']='complete'
    except BaseException as e:meta['status']='failed';meta['error']=str(e);raise
    finally:
        if armed:
            for action in (lambda:gate.device.set_voltage(0),gate.off):
                try:action()
                except BaseException as e:errors.append(str(e))
        for dev in (reader,gate):
            if dev:
                try:dev.close()
                except BaseException as e:errors.append(str(e))
        meta['cleanup_errors']=errors;meta['completed_points']=len(rows);(out/'metadata.json').write_text(json.dumps(meta,indent=2))
        if rows:plot(rows,out)
        if errors:raise RuntimeError('Gate shutdown/close failed: '+'; '.join(errors))
    return out
