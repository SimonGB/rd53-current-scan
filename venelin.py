"""Finite acquisitions through SimonGB/pmod_adc's existing compiled helpers."""
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import time
import numpy as np
try:
    import tomllib
except ImportError:
    import tomli as tomllib


def input_profiles(path, input_setup=None):
    if path:
        with Path(path).open('rb') as f: config=tomllib.load(f)
    else:config={}
    cal=config.get('Calibration',{})
    bits=int(cal.get('PrecisionBits',24))
    if bits not in (16,24): raise ValueError('PrecisionBits must be 16 or 24')
    profiles={}
    # Confirmed RD53 rig: Ch0 is I on all PMODs; Ch3 is I on PMOD3..6.
    kinds_by_pmod={p:['I','dV','dV','I' if p>=3 else 'dV','dV','dV','aV','aV'] for p in range(1,7)}
    for p in range(1,7):
        table=config.get('BoardInputs',{}).get(f'PMOD{p}',{})
        kinds=table.get('Kinds',kinds_by_pmod[p])
        defaults={'dV':cal.get('DiffVoltRef',3.6),'I':cal.get('DiffCurrRef',.012),'aV':cal.get('AbsVoltRef',64)}
        spans=table.get('FullScaleVolts',[defaults[k] for k in kinds])
        shunts=table.get('ShuntOhms',[cal.get('ShuntRef',.005)]*8)
        if any(len(a)!=8 for a in (kinds,spans,shunts)):
            raise ValueError('PMOD profile arrays require eight entries')
        if any(k not in ('dV','I') for k in kinds[:6]) or list(kinds[6:])!=['aV','aV']:
            raise ValueError('Ch0..5 must be dV/I; Ch6..7 must be aV')
        for ch,(kind,span,shunt) in enumerate(zip(kinds,spans,shunts)):
            if not all(math.isfinite(float(x)) and float(x)>0 for x in (span,shunt)):
                raise ValueError('ADC spans/shunts must be positive and finite')
            profiles[f'PMOD{p}_Ch{ch}']={'kind':kind,'full_scale_volts':float(span),
                                        'shunt_ohms':float(shunt),'bits':bits}
    setup=Path(input_setup) if input_setup else (Path(path).parent/'gui_board_inputs.json' if path else None)
    if setup is not None and setup.exists():
        saved=json.loads(setup.read_text(encoding='utf-8'))
        expected=set(profiles)
        if not isinstance(saved,dict) or saved.get('version')!=1:
            raise ValueError('Unsupported saved PMOD input setup')
        records=saved.get('channel_profiles')
        if not isinstance(records,dict) or set(records)!=expected:
            raise ValueError('Saved PMOD input setup must contain all 48 channels')
        for identity,record in records.items():
            if not isinstance(record,dict):raise ValueError(f'{identity}: invalid saved input')
            kind=record.get('kind')
            if kind not in (('dV','I') if int(identity[-1])<6 else ('aV',)):
                raise ValueError(f'{identity}: invalid fitted type')
            values=[record.get('full_scale_volts'),record.get('shunt_ohms')]
            if any(isinstance(v,bool) or v is None or not math.isfinite(float(v)) or float(v)<=0 for v in values):
                raise ValueError(f'{identity}: invalid saved scale/shunt')
            profiles[identity]=dict(kind=kind,full_scale_volts=float(values[0]),shunt_ohms=float(values[1]),bits=bits)
    return profiles


def decode_file(path, channels, profiles):
    """Use header physical IDs, never assume stored-column == global channel."""
    identities=None; values={c:[] for c in channels}; ticks=[]; pending=''
    for raw in Path(path).read_text().splitlines():
        line=raw.strip()
        if not line: continue
        if line.startswith('#'):
            found=re.findall(r'PMOD([1-6])_(?:dV|I|aV|Ch)([0-7])\b',line,re.I)
            if found:
                new=[f'PMOD{p}_Ch{c}' for p,c in found]
                if identities is not None and new!=identities:
                    raise ValueError('ADC header changed within capture')
                if len(new)!=len(set(new)): raise ValueError('Duplicate ADC header IDs')
                identities=new
            continue
        if line.endswith('-'):
            pending+=line[:-1]; continue
        line=pending+line; pending=''
        fields=line.split()
        if identities is None: raise ValueError('ADC data missing physical-channel header')
        if any(c not in identities for c in channels): raise ValueError('Requested channel absent from ADC header')
        if len(fields)!=len(identities)+2: raise ValueError('Malformed ADC data row')
        try:
            int(fields[0],0); tick=int(fields[1],0)
            codes=[int(x) for x in fields[2:]]
        except ValueError as e: raise ValueError('Invalid ADC row') from e
        ticks.append(tick)
        for c in channels:
            profile=profiles[c]; denom=1<<(profile['bits']-1)
            code=codes[identities.index(c)]
            if not -denom < code < denom-1:
                raise ValueError(f'{c}: ADC saturated or code outside signed range')
            scale=profile['full_scale_volts']/denom
            if profile['kind']=='I': scale/=profile['shunt_ohms']
            values[c].append(code*scale)
    if pending or len(ticks)<2: raise ValueError('Incomplete or empty ADC capture')
    return {c:np.asarray(v) for c,v in values.items()},np.asarray(ticks,dtype=np.int64)


class Venelin:
    def __init__(self, root, config, data, channels, sample_rate, capture_time, cancel):
        self.root=Path(root).expanduser().resolve()
        self.profiles=input_profiles(config)
        self.data=Path(data).expanduser().resolve()
        self.channels=channels
        if not channels or len(channels)!=len(set(channels)) or any(not re.fullmatch(r'PMOD[1-6]_Ch[0-7]',c) for c in channels):
            raise ValueError('ADC inputs must be unique physical PMOD channel IDs')
        self.chip_mask=sum(1<<(p-1) for p in {int(c[4]) for c in channels})
        self.drdy_chip=min(int(c[4])-1 for c in channels)
        self.rate=int(sample_rate)
        if sample_rate!=self.rate or self.rate not in (50,62,63,100,125,200,250,400,500,800,1000,1600,2000,3200,4000,6400,8000,16000,32000):
            raise ValueError('Unsupported ADC rate; use a rate accepted by the rebuilt PMOD helpers')
        self.count=max(2,math.ceil(self.rate*capture_time))
        self.cancel=cancel; self.process=None
        self.sample_interval=1/self.rate
        self.identity='Venelin PMOD ADC via pm_adcs helpers'
        self.last_ticks=None

    def command(self, name, args, timeout):
        exe=self.root/'install/bin'/name
        if not exe.is_file(): raise FileNotFoundError(f'Build pmod_adc first: missing {exe}')
        # File-backed logs avoid pipe deadlocks on verbose acquisition output.
        import tempfile
        with tempfile.TemporaryFile(mode='w+') as log:
            self.process=subprocess.Popen([str(exe),*args],cwd=self.root,stdout=log,stderr=log,start_new_session=True)
            deadline=time.monotonic()+timeout
            try:
                while self.process.poll() is None:
                    if self.cancel.is_set(): raise InterruptedError('Stop requested')
                    if time.monotonic()>deadline:
                        log.flush();log.seek(0)
                        diagnostics=log.read()[-6000:]
                        raise TimeoutError(f'{name} timed out after {timeout:g} s; chip mask={hex(self.chip_mask)}, DRDY ADC={self.drdy_chip}, channels={self.channels}, rate={self.rate} S/s, samples={self.count}. Helper output:\n{diagnostics or "(no output)"}')
                    time.sleep(.02)
                if self.process.returncode:
                    log.seek(0)
                    raise RuntimeError(f'{name} failed: {log.read()[-3000:]}')
            finally:
                if self.process.poll() is None:
                    self.process.send_signal(signal.SIGINT)
                    try:self.process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        os.killpg(self.process.pid,signal.SIGKILL);self.process.wait(timeout=3)
                self.process=None

    def connect(self):
        # Normal initialization only; never zero-calibrate live signals.
        args=['--sample-rate',str(self.rate),'--chip-mask',hex(self.chip_mask),
              '--chip-select',str(self.drdy_chip),'--bits',str(next(iter(self.profiles.values()))['bits'])]
        try:self.command('pm_adcs_quick_ini',args+['--dry-run'],10)
        except RuntimeError as e:
            raise RuntimeError('PMOD initialization options rejected. Update pmod_adc and rebuild with bash scripts/build.sh. '+str(e)) from e
        self.command('pm_adcs_quick_ini',args,30)

    def preflight(self):
        self.capture()

    def capture(self):
        return self._capture_samples(self.count)

    def capture_many(self, count):
        if count<1:raise ValueError("Capture count must be positive")
        values=self._capture_samples(self.count*count)
        return [{c:v[i*self.count:(i+1)*self.count] for c,v in values.items()} for i in range(count)]

    def _capture_samples(self, samples):
        old=self.data.stat() if self.data.exists() else None
        numbers=[(int(c[4])-1)*8+int(c[-1]) for c in self.channels]
        lo=sum(1<<n for n in numbers if n<32); hi=sum(1<<(n-32) for n in numbers if n>=32)
        # The LM32 upper-mask loop resumes at the end of the lower-mask walk.
        # Include bit 31 so the first upper bit reads physical ADC channel 32.
        if hi:
            lo |= 1 << 31
        self.command('pm_adcs_startl',['--nsamples',str(samples),
            '--fadc-mask-0-31',hex(lo),'--fadc-mask-32-47',hex(hi),
            '--adc24-flag',hex(1 if next(iter(self.profiles.values()))['bits']==24 else 0),
            '--temp-mask','0x0'],max(10,5*samples/self.rate))
        now=self.data.stat()
        if old and (old.st_ino,old.st_mtime_ns,old.st_size)==(now.st_ino,now.st_mtime_ns,now.st_size):
            raise RuntimeError('ADC helper produced no fresh data; verify data path')
        values,self.last_ticks=decode_file(self.data,self.channels,self.profiles)
        if any(len(v)<samples for v in values.values()):
            raise RuntimeError(f'ADC capture shorter than requested {samples} samples')
        values={c:v[:samples] for c,v in values.items()}
        return values

    def close(self):
        if self.process is not None:
            self.process.send_signal(signal.SIGINT)
            self.process.wait(timeout=3)



