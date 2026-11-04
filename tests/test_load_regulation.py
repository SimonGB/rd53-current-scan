import unittest,tempfile,json
from pathlib import Path
import numpy as np
from mapping import default_profile
from load_regulation import run,validate,formula

class LoadTests(unittest.TestCase):
    def config(self,d):return dict(start=0,stop=2,step=.5,gate_limit=2,gate_current=.05,gate_resistor_w=.1,max_load=.05,max_power=.1,min_vout=.5,settle=.001,sample_rate=1000,capture_time=.001,channel=2,gate_channel=3,vm4='A',vout='B',formula='VM4 / 0.1',name='test',output=d,port='fake',simulate=True,reverse=True)
    def test_simulation(self):
        with tempfile.TemporaryDirectory() as d:
            p=run(self.config(d),default_profile());m=json.loads((p/'metadata.json').read_text());self.assertEqual(m['completed_points'],10);self.assertEqual(m['status'],'complete')
    def test_limits_and_expression(self):
        with tempfile.TemporaryDirectory() as d:
            s=self.config(d);s['stop']=3;s['gate_limit']=3
            with self.assertRaisesRegex(ValueError,'resistor power'):validate(s,default_profile())
            s=self.config(d);s['gate_channel']=2
            with self.assertRaises(ValueError):validate(s,default_profile())
        self.assertAlmostEqual(formula('(VM4 - 0.001) / 0.1',.011),.1)
        with self.assertRaises(ValueError):formula('__import__("os")',0)
    def test_shutdown_on_current_abort(self):
        class Device:
            def __init__(self):self.actions=[]
            def select_channel(self,c):pass
            def query(self,c):return '1'
            def set_voltage(self,v):self.actions.append(v)
        class Gate:
            def __init__(self):self.device=Device();self.off_count=0
            def connect(self):pass
            def prepare(self,*a):pass
            def on(self):pass
            def off(self):self.off_count+=1
            def close(self):pass
        class Reader:
            def connect(self):pass
            def capture(self):return {'A':np.array([.02,.02]),'B':np.array([1.2,1.2])}
            def close(self):pass
        with tempfile.TemporaryDirectory() as d:
            s=self.config(d);s['simulate']=False;gate=Gate()
            with self.assertRaises(RuntimeError):run(s,default_profile(),gate=gate,reader=Reader())
            self.assertGreater(gate.off_count,0);self.assertEqual(gate.device.actions[-1],0)
