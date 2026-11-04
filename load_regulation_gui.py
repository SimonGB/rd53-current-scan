from PyQt6.QtCore import QThread,pyqtSignal
from PyQt6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QLineEdit,QComboBox,QDoubleSpinBox,QSpinBox,QCheckBox,QPushButton,QMessageBox,QScrollArea
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
import threading
from load_regulation import run,validate

class LoadWorker(QThread):
    point=pyqtSignal(object,int);done=pyqtSignal(str,bool)
    def __init__(self,s,p):super().__init__();self.s=s;self.p=p;self.cancel=threading.Event()
    def run(self):
        try:self.done.emit(str(run(self.s,self.p,self.cancel,self.point.emit)),True)
        except BaseException as e:self.done.emit(str(e),False)

class LoadPage(QWidget):
    def __init__(self,station):
        super().__init__(station);self.station=station;self.worker=None;self.rows=[]
        layout=QHBoxLayout(self);scroll=QScrollArea();scroll.setWidgetResizable(True);settings=QWidget();form=QFormLayout(settings);scroll.setWidget(settings);layout.addWidget(scroll)
        note=QLabel('Testboard 2: J1 gate, P9 load enable, M4 differential voltage across 0.1 Ω. DUT supply must already be stable. Gate sweep is open loop. Verify MOSFET DC SOA and fitted 50 Ω resistor power. Ordinary scope ground clips must not bridge M4.');note.setWordWrap(True);form.addRow(note)
        self.gate_channel=QSpinBox();self.gate_channel.setRange(1,4);self.gate_channel.setValue(3);form.addRow('Gate Hameg channel',self.gate_channel)
        self.inputs={}
        for key in ('vm4','vout'):
            c=QComboBox();self.inputs[key]=c;form.addRow(key.upper()+' input',c)
        refresh=QPushButton('Refresh mapped inputs');refresh.clicked.connect(self.refresh);form.addRow(refresh)
        self.expression=QLineEdit('VM4 / 0.1');form.addRow('Iload [A] formula',self.expression)
        self.fields={}
        for key,label,value,maximum in [('start','Gate start [V]',0,5),('stop','Gate stop [V]',2,5),('step','Gate step [V]',.01,1),('gate_limit','Verified gate ceiling [V]',2,5),('gate_current','Gate-channel current limit [A]',.05,.1),('gate_resistor_w','Verified 50 Ω resistor power budget [W]',.1,1),('max_load','Abort above Iload [A]',.05,2),('max_power','Abort above Vout × Iload [W]',.1,5),('min_vout','Abort below Vout [V]',.5,5),('settle','Settling time [s]',.5,30)]:
            box=QDoubleSpinBox();box.setDecimals(4);box.setRange(0,maximum);box.setValue(value);self.fields[key]=box;form.addRow(label,box)
        self.reverse=QCheckBox('Include downward sweep');form.addRow(self.reverse)
        self.sim=QCheckBox('Simulate (no hardware)');form.addRow(self.sim)
        self.verified=QCheckBox('Verified wiring, resistor and MOSFET DC limits');form.addRow(self.verified)
        start=QPushButton('Start load regulation');start.clicked.connect(self.start);form.addRow(start)
        stop=QPushButton('Stop / gate off');stop.clicked.connect(self.stop);form.addRow(stop)
        right=QWidget();rl=QVBoxLayout(right);layout.addWidget(right,1);self.status=QLabel('Ready');self.status.setWordWrap(True);rl.addWidget(self.status);self.figure=Figure(figsize=(7,5));self.canvas=FigureCanvasQTAgg(self.figure);rl.addWidget(self.canvas);self.refresh()
    def refresh(self):
        mappings=self.station.snapshot()['mappings']
        for key,c in self.inputs.items():
            old=c.currentData();c.clear()
            for m in mappings:c.addItem(f"{m['board']} / {m['testpoint']} ({m['channel']})",m['channel'])
            index=c.findData(old)
            if index<0:index=next((i for i,m in enumerate(mappings) if ('m4' if key=='vm4' else 'vout') in m['testpoint'].lower()),0)
            c.setCurrentIndex(index)
    def is_running(self):return bool(self.worker and self.worker.isRunning())
    def start(self):
        s=self.station
        if self.is_running() or s.running or s.dg4162_page.is_running() or s.measurements_page.startup_page.is_running():return
        try:
            if not self.sim.isChecked() and not self.verified.isChecked():raise ValueError('Verify board limits and wiring first')
            config={k:v.value() for k,v in self.fields.items()};config.update(gate_channel=self.gate_channel.value(),channel=s.hmp.value(),port=s.port.text(),name=s.name.text(),vm4=self.inputs['vm4'].currentData(),vout=self.inputs['vout'].currentData(),formula=self.expression.text(),reverse=self.reverse.isChecked(),simulate=self.sim.isChecked(),sample_rate=s.fields['sample_rate'].value(),capture_time=s.fields['capture_time'].value())
            profile=validate(config,s.snapshot());self.rows=[];self.worker=LoadWorker(config,profile);self.worker.point.connect(self.point);self.worker.done.connect(self.finished)
            s.boardtabs.setEnabled(False);s.table.setEnabled(False);s.backend.setEnabled(False);s.pico_pinning.setEnabled(False);self.worker.start();self.status.setText('Running')
        except Exception as e:QMessageBox.warning(self,'Cannot start load sweep',str(e))
    def stop(self):
        if self.is_running():self.worker.cancel.set();self.status.setText('Stopping / gate shutdown requested')
    def point(self,r,total):
        self.rows.append(r);self.status.setText(f"{len(self.rows)}/{total} · {r['Iload_A']*1000:.3f} mA · {r['load_power_W']:.3f} W")
        self.figure.clear();ax=self.figure.subplots()
        for direction in ('up','down'):
            rr=[r for r in self.rows if r['direction']==direction]
            if rr:ax.plot([r['Iload_A']*1000 for r in rr],[r['Vout_V'] for r in rr],label=direction)
        ax.set(xlabel='Measured load current [mA]',ylabel='Vout [V]');ax.grid();ax.legend();self.figure.tight_layout();self.canvas.draw_idle()
    def finished(self,message,ok):
        s=self.station;s.boardtabs.setEnabled(True);s.table.setEnabled(True);s.backend.setEnabled(True);s.pico_pinning.setEnabled(True);self.status.setText(('Complete · ' if ok else 'Stopped/error · ')+message)
