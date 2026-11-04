#!/usr/bin/env python3
"""Desktop RD53 test station: wiring editor and live current scans."""
import copy
import json
from pathlib import Path
import sys
import os
import threading
import time

# Avoid system GTK/GNOME theme plugins whose GSettings schema may mismatch
# the libraries loaded by a scientific Python environment. Process-local only.
if sys.platform.startswith("linux") and os.environ.get("RD53_NATIVE_QT_THEME") != "1":
    os.environ["QT_QPA_PLATFORMTHEME"] = "generic"
    os.environ["QT_STYLE_OVERRIDE"] = "Fusion"
from PyQt6.QtCore import Qt,QThread,pyqtSignal,QRectF,QSize,QStandardPaths,QTimer
from PyQt6.QtGui import QColor,QPainter,QPen,QPixmap,QFont,QIcon,QBrush
from PyQt6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,
 QFormLayout,QLabel,QLineEdit,QPushButton,QComboBox,QCheckBox,QSpinBox,QDoubleSpinBox,
 QGroupBox,QTableWidget,QTableWidgetItem,QHeaderView,QSplitter,QTabWidget,QPlainTextEdit,
 QFileDialog,QInputDialog,QMessageBox,QProgressBar,QScrollArea,QSizePolicy,
 QDialog,QDialogButtonBox,QToolButton,QMenu,QListWidget,QListWidgetItem,QAbstractItemView,QStyledItemDelegate,QColorDialog,QStackedWidget,QToolBar)
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from mapping import default_profile,validate_profile
from scan import parser
from station import run_mapped
from run_comments import RunComments
from board_overview import BoardOverview
from testpoint_pinning import point_color
from sweep_plots import draw_sweep, export_sweeps
from history_viewer import HistoryViewer
from progress_estimate import ProgressEstimate,duration
from board_setup import add_boards,auto_assign,delete_testpoint,active_profile
from connections import endpoints,endpoint_label,add_connection,connection_points,prune_connections


class AbortReasonDialog(QDialog):
    """Cannot dismiss a user abort without recording a non-empty reason."""
    def reject(self):pass

    def closeEvent(self,event):event.ignore()


class Worker(QThread):
    point=pyqtSignal(object)
    done=pyqtSignal(str,bool)
    def __init__(self,args,profile):
        super().__init__();self.args=args;self.profile=profile;self.stop=threading.Event();self.notes=RunComments(args.comments)
    def run(self):
        try:
            out=run_mapped(self.args,self.profile,self.stop,self.point.emit,notes=self.notes)
            self.output_directory=out
            self.done.emit(f'Completed · {out}',True)
        except BaseException as e:self.done.emit(f'{type(e).__name__}: {e}',False)


class ChannelDelegate(QStyledItemDelegate):
    def __init__(self,window):super().__init__(window.table);self.window=window
    def createEditor(self,parent,option,index):
        editor=QComboBox(parent)
        for channel,label in self.window.input_choices():editor.addItem(label,channel)
        return editor
    def setEditorData(self,editor,index):editor.setCurrentIndex(editor.findData(index.data()))
    def setModelData(self,editor,model,index):model.setData(index,editor.currentData(),Qt.ItemDataRole.EditRole)


class BoardView(QWidget):
    clicked=pyqtSignal(str)
    place=pyqtSignal(float,float)
    def __init__(self):
        super().__init__();self.board={};self.mappings=[];self.selected='';self.edit=False
        self._path=None;self._pix=QPixmap();self.compact=False
        self.setMinimumHeight(180);self.setMaximumHeight(340)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding)
    def image(self):
        path=self.board.get('image','')
        if path!=self._path:self._pix=QPixmap(path);self._path=path
        return self._pix
    def content_rect(self):
        available=QRectF(24,18,max(1,self.width()-48),max(1,self.height()-48))
        pix=self.image();ratio=pix.width()/pix.height() if not pix.isNull() else 2.3
        width=min(available.width(),available.height()*ratio);height=width/ratio
        return QRectF(available.center().x()-width/2,available.center().y()-height/2,width,height)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r=self.content_rect();pix=self.image()
        if not pix.isNull():p.drawPixmap(r.toRect(),pix)
        else:
            p.setBrush(QColor('#123c3b'));p.setPen(QPen(QColor('#297570'),2));p.drawRoundedRect(r,12,12)
            p.setPen(QColor('#b7dcd6'));p.setFont(QFont('Sans',10));p.drawText(r.toRect(),Qt.AlignmentFlag.AlignCenter,
                self.board.get('id','') if self.compact else 'RD53 v2 · '+self.board.get('id','')+'\nSchematic view — positions unverified')
        for tp in self.board.get('testpoints',[]):
            x=r.left()+tp['x']*r.width();y=r.top()+tp['y']*r.height()
            matches=[m for m in self.mappings if m['board']==self.board.get('id') and m['testpoint']==tp['name']]
            p.setBrush(QColor(tp.get('color','#60d5b5' if matches else '#9cabbc')))
            p.setPen(QPen(QColor('#fbbf24' if tp['name']==self.selected else '#081820'),3 if tp['name']==self.selected else 2));p.drawEllipse(int(x-7),int(y-7),14,14)
            p.setPen(QColor('#ffffff'));p.setFont(QFont('Sans',9))
            text=tp['name']+(' ← '+matches[0]['channel'] if matches and not self.compact else '')
            label_width=42 if self.compact else 170
            p.drawText(int(max(2,min(x-(20 if self.compact else 45),self.width()-label_width))),int(min(y+24,self.height()-4)),text)
        p.end()
    def mousePressEvent(self,event):
        r=self.content_rect();pos=event.position();x=(pos.x()-r.left())/r.width();y=(pos.y()-r.top())/r.height()
        if not 0<=x<=1 or not 0<=y<=1:return
        if self.edit:self.place.emit(x,y);return
        for tp in self.board.get('testpoints',[]):
            if ((x-tp['x'])*r.width())**2+((y-tp['y'])*r.height())**2<20**2:
                self.clicked.emit(tp['name']);return


class Window(QMainWindow):
    def __init__(self):
        super().__init__();self.setWindowTitle('RD53 · Powering Test Station')
        screen=QApplication.primaryScreen().availableGeometry();self.resize(min(1380,int(screen.width()*.95)),min(920,int(screen.height()*.92)))
        self.profile=default_profile();self.worker=None;self.rows=[];self.running=False;self.clock=None;self.estimate_state='preview'
        root=QWidget();layout=QVBoxLayout(root)
        header=QHBoxLayout();title=QLabel('RD53  /  Powering Test Station');title.setStyleSheet('font-size:24px;font-weight:700;color:#e2f0ff')
        header.addWidget(title);header.addStretch();
        self.history_windows=[]
        open_run=QPushButton('Open old measurements…');open_run.clicked.connect(self.open_history);header.addWidget(open_run)
        compare_rext=QPushButton('Compare sweeps…')
        compare_rext.setToolTip('Overlay input-current sweeps for different external resistors from saved runs.')
        compare_rext.clicked.connect(self.open_rext_compare)
        header.addWidget(compare_rext)
        self.state=QLabel('READY');header.addWidget(self.state);layout.addLayout(header)
        sub=QLabel('Map your wiring • capture fluctuations • compare boards');sub.setStyleSheet('color:#91a6bb');layout.addWidget(sub)
        splitter=QSplitter();layout.addWidget(splitter,1)
        left=QWidget();ll=QVBoxLayout(left)
        side=QWidget();side.setMinimumWidth(335);side.setMaximumWidth(450);sideLayout=QVBoxLayout(side);sideLayout.setContentsMargins(0,0,0,0)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(left);sideLayout.addWidget(scroll);splitter.addWidget(side)
        tabs=QTabWidget();ll.addWidget(tabs)
        setup=QWidget();form=QFormLayout(setup);self.scan_form=form;tabs.addTab(setup,'Scan setup')
        self.backend=QComboBox();self.backend.addItems(['pico','venelin']);form.addRow('Measurement source',self.backend)
        self.port=QLineEdit('/dev/hmp4040-1');form.addRow('Hameg serial port',self.port)
        self.hmp=QSpinBox();self.hmp.setRange(1,4);self.hmp.setValue(2);form.addRow('Hameg channel',self.hmp)
        self.fields={}
        for name,label,value,maximum,decimals in [('start','Start [mA]',5,10000,3),('stop','Stop [mA]',50,10000,3),
            ('step','Step [mA]',5,10000,3),('max_current','Maximum [mA]',450,10000,3),
            ('voltage_limit','Compliance [V]',3.5,32,3),('settle','Settling [s]',1,3600,3),
            ('capture_time','Capture window [s]',.02,60,4),('sample_rate','Sample rate [S/s]',1000000,100000000,0)]:
            box=QDoubleSpinBox();box.setDecimals(decimals);box.setRange(0,maximum);box.setValue(value)
            self.fields[name]=box;form.addRow(label,box)
        self.captures=QSpinBox();self.captures.setRange(1,10000);self.captures.setValue(10);form.addRow('Captures per point',self.captures)
        self.sweep_mode=QComboBox();self.sweep_mode.addItems(['Current','Voltage'])
        self.sweep_mode.setToolTip('Voltage mode sweeps the Hameg voltage setpoint with the configured maximum current enforced as a protective current limit.')
        form.addRow('Sweep mode',self.sweep_mode)
        # Same controls keep their positions; cache each mode's distinct values.
        self._last_sweep_mode='Current'
        self._sweep_presets={'Current':{'start':5.0,'stop':50.0,'step':5.0},
                             'Voltage':{'start':0.1,'stop':1.5,'step':0.05}}
        self.sweep_mode.currentTextChanged.connect(self.update_sweep_mode)
        self.name=QLineEdit('board1');form.addRow('Run name',self.name)
        self.plot_title=QLineEdit('5 RD53b in 3 serial domains');form.addRow('Plot title',self.plot_title)
        self.plot_configuration=QLineEdit('3 serial domains: Boards (1 & 2) → (3 & 4) → 5');form.addRow('Configuration',self.plot_configuration)
        self.show_configuration=QCheckBox('Show configuration box');self.show_configuration.setChecked(True);form.addRow(self.show_configuration)
        self.show_configuration.toggled.connect(self.plot_configuration.setEnabled)
        self.show_configuration.toggled.connect(self.redraw)
        self.plot_configuration.setToolTip('Edit the note shown in the plots. The checkbox controls visibility; text is retained.')
        self.plot_configuration.textChanged.connect(self.redraw)
        self.show_difference=QCheckBox('Show Vin − Vout subplot');self.show_difference.setChecked(True);form.addRow(self.show_difference)
        self.show_difference.setToolTip('Regulator voltage drop, not shunted current. Requires Vin and Vout at the same point.')
        self.show_difference.toggled.connect(self.redraw)
        self._plot_max_presets={'Current':100.0,'Voltage':2.0}
        self.plot_max=QDoubleSpinBox();self.plot_max.setRange(.001,10000);self.plot_max.setDecimals(3);self.plot_max.setValue(100)
        form.addRow('Plot maximum [mA]',self.plot_max)
        self.update_sweep_mode()
        self.plot_title.textChanged.connect(self.redraw);self.plot_max.valueChanged.connect(self.redraw)
        self.save_plots_button=QPushButton('Save Plots…')
        self.save_plots_button.setToolTip('Export currently displayed plots to PNG and PDF after editing the title or configuration.')
        self.save_plots_button.clicked.connect(self.save_plots)
        self.save_plots_button.setEnabled(False)
        form.addRow(self.save_plots_button)
        notespage=QWidget();noteslayout=QVBoxLayout(notespage)
        noteslabel=QLabel('Edit comments during the scan — saved immediately with timestamped revisions.');noteslabel.setWordWrap(True);noteslayout.addWidget(noteslabel)
        self.comments=QPlainTextEdit();self.comments.setPlaceholderText('Board ID, wiring changes, temperature, observations, unusual behaviour…')
        self.comments.textChanged.connect(self.notes_changed)
        noteslayout.addWidget(self.comments);tabs.addTab(notespage,'Comments')
        self.reverse=QCheckBox('Include downward sweep');self.reverse.setChecked(True);form.addRow(self.reverse)
        self.raw=QCheckBox('Save every raw capture');form.addRow(self.raw)
        self.sim=QCheckBox('Simulation (no hardware)');self.sim.setChecked(True);form.addRow(self.sim)
        self.verified=QCheckBox('Wiring and safe limits verified');form.addRow(self.verified)
        adcpage=QWidget();af=QFormLayout(adcpage);tabs.addTab(adcpage,'Venelin / ADC')
        self.adcfields={}
        for n,label in [('root','pmod_adc repository'),('config','Board config.toml'),('data','Decoded fadc.dat')]:
            row=QWidget();hl=QHBoxLayout(row);hl.setContentsMargins(0,0,0,0);edit=QLineEdit();btn=QPushButton('Browse')
            self.adcfields[n]=edit;hl.addWidget(edit);hl.addWidget(btn);af.addRow(label,row)
            btn.clicked.connect(lambda _,key=n:self.browse_adc(key))
        self.inputinfo=QPushButton('Show effective ADC types / units');self.inputinfo.clicked.connect(self.show_inputs);af.addRow(self.inputinfo)
        note=QLabel('Uses built install/bin helpers. Close the PMOD GUI first.\nSerial device is configured by the pmod_adc build.\nSelect 250–32000 S/s; fitted input types come from config.toml.\nNormal initialization runs before each scan; no zero calibration.');note.setWordWrap(True);af.addRow(note)
        note=QLabel('Multiple boards share one swept supply channel.\nInput assignment records wiring; it does not switch connections.\nADC inputs are not isolated: verify chain common-mode limits.');note.setWordWrap(True);ll.addWidget(note)
        buttons=QHBoxLayout();self.startbtn=QPushButton('▶  Start scan');self.startbtn.setStyleSheet('background:#177e6a;font-weight:700')
        self.stopbtn=QPushButton('■  Stop');self.stopbtn.setEnabled(False);buttons.addWidget(self.startbtn);buttons.addWidget(self.stopbtn);sideLayout.addLayout(buttons)
        self.progress=QProgressBar();self.progress.setRange(0,100)
        progressrow=QHBoxLayout();progressrow.addWidget(self.progress,1);self.eta=QLabel('Estimating…');self.eta.setMinimumWidth(115);progressrow.addWidget(self.eta);sideLayout.addLayout(progressrow)
        right=QWidget();right.setMinimumWidth(0);rl=QVBoxLayout(right);splitter.addWidget(right);splitter.setSizes([350,950])
        tools=QHBoxLayout();self.boardselect=QComboBox();self.boardselect.setMinimumContentsLength(8)
        self.boardselect.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);tools.addWidget(self.boardselect)
        self.include=QCheckBox('Include in scan');self.include.setChecked(True);self.include.toggled.connect(self.enable_board);tools.addWidget(self.include)
        quick=QPushButton('Quick setup…');quick.clicked.connect(self.quick_setup);tools.addWidget(quick)
        tool=QToolButton();tool.setText('Board tools');tool.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup);menu=QMenu(tool)
        for title,fn in [('Add boards…',self.add_board),('Duplicate selected',self.duplicate_board),('Auto-assign inputs…',self.auto_inputs),
                         ('Remove selected board',self.remove_board),('Load photo',self.load_photo),('Import thesis PDF figure…',self.import_thesis),
                         ('Save profile',self.save_profile),('Load profile',self.load_profile)]:
            menu.addAction(title,fn)
        tool.setMenu(menu);tools.addWidget(tool);tools.addStretch();rl.addLayout(tools)
        self.boardtabs=QTabWidget();self.overview=BoardOverview(BoardView);self.boardtabs.addTab(self.overview,'All boards · assign inputs')
        self.view=BoardView();self.boardtabs.addTab(self.view,'Selected board · place markers');rl.addWidget(self.boardtabs)
        self.overview.assigned.connect(self.assign_from_card);self.overview.enabled.connect(self.include_from_card)
        self.overview.focused.connect(self.focus_from_card);self.overview.placed.connect(self.place_from_card)
        editrow=QHBoxLayout();self.editpoints=QCheckBox('Place / move testpoints on click');editrow.addWidget(self.editpoints)
        colors=QPushButton('Testpoint colors…');colors.clicked.connect(self.edit_testpoint_colors);editrow.addWidget(colors)
        remove=QPushButton('Remove testpoint');remove.clicked.connect(self.remove_testpoint);editrow.addWidget(remove);editrow.addStretch();rl.addLayout(editrow)
        self.table=QTableWidget(0,6);self.table.setHorizontalHeaderLabels(['RD53 board','Testpoint','Measurement input','Probe × (Pico)','BNC ±range [V] (Pico)','Plotting'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch);self.table.setMaximumHeight(170);self.table.setMinimumHeight(110);rl.addWidget(self.table)
        from pico_pinning_gui import PicoPinning
        self.pico_pinning=PicoPinning(self);rl.addWidget(self.pico_pinning)
        self.table.setItemDelegateForColumn(2,ChannelDelegate(self))
        self.table.cellDoubleClicked.connect(self.edit_plotting)
        mapbuttons=QHBoxLayout()
        for title,fn in [('Add assignment',self.add_mapping),('Add connection…',self.add_connection_dialog),('Remove selected',self.remove_mapping)]:
            btn=QPushButton(title);btn.clicked.connect(fn);mapbuttons.addWidget(btn)
        self.advanced_pinning=QCheckBox('Advanced assignments');self.advanced_pinning.toggled.connect(self.refresh_board);mapbuttons.addWidget(self.advanced_pinning)
        self.showall=QCheckBox('All wiring rows');self.showall.toggled.connect(self.refresh_board);mapbuttons.addWidget(self.showall)
        self.plotall=QCheckBox('Plot all boards');self.plotall.setChecked(True);self.plotall.toggled.connect(self.redraw);mapbuttons.addWidget(self.plotall)
        mapbuttons.addStretch();rl.addLayout(mapbuttons)
        rtabs=QTabWidget();rl.addWidget(rtabs,1)
        self.figure=Figure(figsize=(7,5),facecolor='white');self.canvas=FigureCanvasQTAgg(self.figure)
        self.down_figure=Figure(figsize=(7,5),facecolor='white');self.down_canvas=FigureCanvasQTAgg(self.down_figure)
        for canvas,label in [(self.canvas,'Up sweep'),(self.down_canvas,'Down sweep')]:
            canvas.setMinimumSize(200,280);canvas.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding)
            plot_scroll=QScrollArea();plot_scroll.setWidgetResizable(True);plot_scroll.setWidget(canvas);rtabs.addTab(plot_scroll,label)
        self.log=QPlainTextEdit();self.log.setReadOnly(True);rtabs.addTab(self.log,'Run log')
        self.readout=QLabel('No measurements yet');self.readout.setWordWrap(True);self.readout.setMaximumHeight(65);self.readout.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);rl.addWidget(self.readout)
        self.backend.currentTextChanged.connect(self.change_backend);self.boardselect.currentTextChanged.connect(self.refresh_board)
        self.view.clicked.connect(self.select_point);self.view.place.connect(self.place_point)
        self.editpoints.toggled.connect(self.set_edit_mode)
        self.startbtn.clicked.connect(self.start);self.stopbtn.clicked.connect(self.stop)
        self.table.itemChanged.connect(self.mapping_changed);self.rebuild();self.redraw()
        self.eta_timer=QTimer(self);self.eta_timer.setInterval(1000);self.eta_timer.timeout.connect(self.update_eta);self.eta_timer.start()
        for box in self.fields.values():box.valueChanged.connect(self.reset_eta)
        self.captures.valueChanged.connect(self.reset_eta);self.reverse.toggled.connect(self.reset_eta);self.sim.toggled.connect(self.reset_eta)
        self.update_eta()
        # Four-stage workflow: reuse the original board/Hameg splitter as
        # one intact widget. No fragile takeAt()/reparent operations.
        from dg4162_gui import DG4162Page
        from workflow_pages import InstrumentPage,LiveDashboard,MeasurementPage
        self.station_tabs=QTabWidget(self)
        self.dg4162_page=DG4162Page(self,profile_provider=self.dg_measurement_profile)
        self.instruments_page=InstrumentPage(self,self.dg4162_page)
        self.station_tabs.addTab(self.instruments_page,'1 · Instruments')
        self.station_tabs.addTab(root,'2 · Boards & pinning')
        self.measurements_page=MeasurementPage(self,self.dg4162_page)
        self.station_tabs.addTab(self.measurements_page,'3 · Measurements')
        self.live_dashboard=LiveDashboard(self)
        live_stop=QPushButton('■ Stop active acquisition')
        live_stop.clicked.connect(self.stop_active_measurement)
        self.live_dashboard.layout().insertWidget(1,live_stop)
        self.station_tabs.addTab(self.live_dashboard,'4 · Live output')
        analysis=QWidget(self)
        analysis_layout=QVBoxLayout(analysis)
        analysis_layout.addWidget(QLabel('5  ·  Saved measurements and analysis'))
        history_button=QPushButton('Open saved measurements…')
        history_button.clicked.connect(self.open_history)
        analysis_layout.addWidget(history_button)
        combine_button=QPushButton('Combine saved measurements…');combine_button.clicked.connect(self.open_measurement_comparison);analysis_layout.addWidget(combine_button)
        compare_button=QPushButton('Compare sweeps / Rext / Vofshalf…')
        compare_button.clicked.connect(self.open_rext_compare)
        analysis_layout.addWidget(compare_button)
        analysis_layout.addStretch()
        self.station_tabs.addTab(analysis,'5 · Analysis')
        self.setCentralWidget(self.station_tabs)
        self.station_tabs.currentChanged.connect(self.change_measurement_mode)
        self.dg4162_page.acquisition_started.connect(self.begin_rigol_live)
        self.dg4162_page.point_updated.connect(self.live_dashboard.update_dg)
        self.dg4162_page.acquisition_tick.connect(self.live_dashboard.tick_dg)
        self.dg4162_page.acquisition_finished.connect(self.finish_rigol_live)
        self._previous_station_tab=0
        self.measure_menu=self.menuBar().addMenu('Workflow')
        for index,title in enumerate((
                '1  Instruments','2  Boards and pinning',
                '3  Measurement procedures','4  Live output',
                '5  Saved results / analysis')):
            self.measure_menu.addAction(
                title,lambda checked=False,i=index:
                self.station_tabs.setCurrentIndex(i))
        self.measure_menu.addSeparator()
        for title in ('Startup sequences (CLI)',):
            action=self.measure_menu.addAction(title)
            action.setEnabled(False)
        self.setStyleSheet(self.styleSheet()+'''QMainWindow,QWidget {background:#0c1825;color:#d8e5f2;font-size:12px;}
            QLineEdit,QDoubleSpinBox,QSpinBox,QComboBox,QPlainTextEdit,QTableWidget {background:#172a3c;border:1px solid #30475d;border-radius:5px;padding:4px;}
            QPushButton {background:#22394e;border:1px solid #36546b;border-radius:6px;padding:7px;}
            QPushButton:disabled {color:#617488;} QHeaderView::section {background:#22394e;padding:5px;}
            QTabBar::tab {background:#172a3c;padding:7px;} QTabBar::tab:selected {background:#28506c;}
            QProgressBar {border:1px solid #30475d;border-radius:5px;text-align:center;} QProgressBar::chunk {background:#33b393;}''')

    def sync_overview(self):
        try:mappings=self.read_mapping()
        except ValueError:mappings=[]
        self.overview.sync(self.profile['boards'],mappings,self.input_choices(),self.running,self.editpoints.isChecked(),self.boardselect.currentText(),self.view.selected)

    def assign_from_card(self,board,point,channel):
        if self.running:return
        if channel and (board,point) in connection_points(self.profile):
            if self.backend.currentText()!='venelin' or self.fitted_inputs()[channel]['kind']!='dV':
                QMessageBox.warning(self,'Differential input required','Use an unused dV input for a connection measurement.');self.sync_overview();return
        mappings=self.read_mapping()
        if channel and any(m['channel']==channel and (m['board'],m['testpoint'])!=(board,point) for m in mappings):
            QMessageBox.warning(self,'Input already assigned','Choose an unused input, or clear its existing assignment first.');self.sync_overview();return
        existing=next((m for m in mappings if (m['board'],m['testpoint'])==(board,point)),None)
        mappings=[m for m in mappings if (m['board'],m['testpoint'])!=(board,point)]
        if channel:
            record=existing or dict(board=board,testpoint=point,probe=1,range=2)
            record['channel']=channel;mappings.append(record)
        self.profile['mappings']=mappings;self.verified.setChecked(False);self.rebuild()

    def include_from_card(self,board,value):
        if self.running:return
        next(b for b in self.profile['boards'] if b['id']==board)['enabled']=value
        self.verified.setChecked(False);self.refresh_board()

    def focus_from_card(self,board,point):
        self.boardselect.setCurrentText(board);self.select_point(point)

    def place_from_card(self,board,x,y):
        if self.running:return
        self.boardselect.setCurrentText(board);self.place_point(x,y)

    def set_edit_mode(self,value):
        self.view.edit=value and not self.running;self.sync_overview()

    def new_estimate(self):
        from scan import current_points
        count=len(current_points(self.fields['start'].value(),self.fields['stop'].value(),self.fields['step'].value()))*(2 if self.reverse.isChecked() else 1)
        recording=self.captures.value()*self.fields['capture_time'].value()
        overhead=.7 if self.backend.currentText()=='venelin' else .5+self.captures.value()*.02
        if self.sim.isChecked():return ProgressEstimate(count,.05,startup=.1,finalization=2)
        return ProgressEstimate(count,self.fields['settle'].value()+recording+overhead,
            startup=5 if self.backend.currentText()=='venelin' else 2,finalization=2)

    def reset_eta(self,*_):
        if not self.running:self.estimate_state='preview';self.clock=None
        self.update_eta()

    def update_eta(self):
        try:
            if not self.running and self.estimate_state=='preview':
                estimate=self.new_estimate();self.eta.setText('≈ '+duration(estimate.remaining(time.monotonic()))+' total')
                self.eta.setToolTip('Initial estimate includes recording, settling and provisional setup/readout overhead. Refines after completed points.');return
            if self.clock is None:return
            now=time.monotonic();elapsed=duration(now-self.clock.started)
            if self.estimate_state=='done':text='Done · '+elapsed
            elif self.estimate_state=='stopped':text='Stopped · '+elapsed
            elif self.estimate_state=='stopping':text='Stopping…'
            else:
                remaining=self.clock.remaining(now)
                text='Finalizing…' if remaining is None else '≈ '+duration(remaining)+' left'
            self.eta.setText(text);self.eta.setToolTip('Elapsed: '+elapsed+'; estimate adapts to recent completed points. Initialization, timeouts and final file saving may take longer.')
        except (ValueError,OverflowError):self.eta.setText('Set scan range')

    def browse_adc(self,key):
        path=QFileDialog.getExistingDirectory(self,'pmod_adc repository') if key=='root' else QFileDialog.getOpenFileName(self,'Choose '+key)[0]
        if not path:return
        self.adcfields[key].setText(path)
        if key=='root':
            self.adcfields['config'].setText(str(Path(path)/'exe/pgm/config.toml'))
            self.adcfields['data'].setText(str(Path(path)/'exe/pgm/fadc.dat'))

    def show_inputs(self):
        try:
            from venelin import input_profiles
            profiles=input_profiles(self.adcfields['config'].text())
            lines=[]
            for m in self.read_mapping():
                p=profiles[m['channel']];unit='A' if p['kind']=='I' else 'V'
                full=p['full_scale_volts']/(p['shunt_ohms'] if unit=='A' else 1)
                lines.append(f"{m['channel']} → {m['board']} {m['testpoint']}: {p['kind']}, [{unit}], full scale {full:g} {unit}")
            setup=Path(self.adcfields['config'].text()).parent/'gui_board_inputs.json'
            source=str(setup) if setup.exists() else self.adcfields['config'].text()+' + confirmed RD53 defaults'
            QMessageBox.information(self,'Effective ADC input scaling','Source: '+source+'\n\n'+'\n'.join(lines))
        except Exception as e:QMessageBox.warning(self,'Cannot read ADC input setup',str(e))

    def read_mapping(self):
        result=[]
        for row in range(self.table.rowCount()):
            texts=[self.table.item(row,c).text().strip() if self.table.item(row,c) else '' for c in range(5)]
            item=self.table.item(row,5)
            style=item.data(Qt.ItemDataRole.UserRole) if item else {}
            style=style if isinstance(style,dict) else {}
            result.append(dict(board=texts[0],testpoint=texts[1],channel=texts[2],
                               probe=float(texts[3]),range=float(texts[4]),
                               color=point_color(self.profile,texts[0],texts[1]) or style.get('color',''),linestyle=style.get('linestyle',''),
                               marker=style.get('marker','')))
        return result

    def edit_plotting(self,row,col):
        if col!=5 or self.running:return
        item=self.table.item(row,5)
        if item is None:return
        style=item.data(Qt.ItemDataRole.UserRole) or {}
        dialog=QDialog(self);dialog.setWindowTitle('Plotting · '+self.table.item(row,1).text())
        layout=QFormLayout(dialog)
        mode=QComboBox();mode.addItems(['Auto (board/signal defaults)','Custom'])
        mode.setCurrentIndex(1 if any(style.get(k) for k in ('color','linestyle','marker')) else 0)
        layout.addRow('Style',mode)
        chosen=[style.get('color','')]
        color=QPushButton(chosen[0] or 'Choose color…')
        def pick_color():
            initial=QColor(chosen[0]) if chosen[0] else QColor('#56B4E9')
            value=QColorDialog.getColor(initial,dialog,'Line color')
            if value.isValid():
                chosen[0]=value.name()
                color.setText(chosen[0])
        color.clicked.connect(pick_color);layout.addRow('Color',color)
        line=QComboBox()
        for label,value in [('Auto',''),('Solid','-'),('Dashed','--'),('Dotted',':'),
                            ('Dash-dot','-.'),('No line','None')]:
            line.addItem(label,value)
        line.setCurrentIndex(max(0,line.findData(style.get('linestyle',''))))
        layout.addRow('Line',line)
        marker=QComboBox()
        for label,value in [('Auto',''),('Circle','o'),('Square','s'),('Triangle up','^'),
                            ('Triangle down','v'),('Diamond','D'),('Cross','x'),
                            ('Plus','+'),('Star','*'),('Point','.'),('No marker','None')]:
            marker.addItem(label,value)
        marker.setCurrentIndex(max(0,marker.findData(style.get('marker',''))))
        layout.addRow('Symbol',marker)
        note=QLabel('Custom options left on Auto use the usual board color and signal style.')
        note.setWordWrap(True);layout.addRow(note)
        def toggle():
            enabled=mode.currentIndex()==1
            for widget in (color,line,marker):widget.setEnabled(enabled)
        mode.currentIndexChanged.connect(toggle);toggle()
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        layout.addRow(buttons);buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        custom=mode.currentIndex()==1
        updated={'color':chosen[0] if custom else '',
                 'linestyle':line.currentData() if custom else '',
                 'marker':marker.currentData() if custom else ''}
        self.table.blockSignals(True)
        try:
            item.setData(Qt.ItemDataRole.UserRole,updated)
            parts=[updated['color'],line.currentText() if updated['linestyle'] else '',
                   marker.currentText() if updated['marker'] else '']
            item.setText(' · '.join(x for x in parts if x) or 'Auto')
            item.setBackground(QBrush(QColor(updated['color'])) if updated['color'] else QBrush())
        finally:
            self.table.blockSignals(False)
        for b in self.profile['boards']:
            for tp in b['testpoints']:
                if b['id']==self.table.item(row,0).text() and tp['name']==self.table.item(row,1).text() and updated['color']:tp['color']=updated['color']
        by_point={(m['board'],m['testpoint']):m for m in self.read_mapping()}
        for record in self.rows:
            setting=by_point.get((record['board'],record['testpoint']))
            if setting:
                for key in ('color','linestyle','marker'):record[key]=setting[key]
        self.refresh_board()

    def mapping_changed(self,item):
        if item.column()==5:
            style=item.data(Qt.ItemDataRole.UserRole) or {}
            if style.get('color'):
                row=item.row()
                for b in self.profile['boards']:
                    for tp in b['testpoints']:
                        if b['id']==self.table.item(row,0).text() and tp['name']==self.table.item(row,1).text():tp['color']=style['color']
        if item.column()==3 and not self.running:
            try:
                from probe_correction import factor,scale_rows
                row=item.row()
                key=tuple(self.table.item(row,c).text().strip() for c in (0,1,2))
                value=factor(item.text())
                profile=getattr(self,'captured_profile',{})
                matching=next((m for m in profile.get('mappings',[]) if (m['board'],m['testpoint'],m['channel'])==key),None)
                if matching and profile.get('backend')=='pico' and self.rows:
                    corrections=dict(getattr(self,'captured_probe_corrections',{}));corrections[key[2]]=value
                    directory=getattr(self,'captured_directory',None)
                    if directory:(Path(directory)/'probe_corrections.json').write_text(json.dumps(corrections,indent=2)+'\n')
                    scale_rows(self.rows,profile,corrections);self.captured_probe_corrections=corrections
                    self.live_dashboard.update_dc(self.rows,self.progress.value(),self.progress.maximum())
                    self.overview.readings(self.rows[-len(profile['mappings']):])
                if hasattr(self,'measurements_page'):
                    self.measurements_page.startup_page.probe_mapping_changed(key,value)
            except (ValueError,TypeError) as error:
                self.log.appendPlainText('Probe correction: '+str(error))
            except OSError as error:
                self.log.appendPlainText('Could not save probe correction: '+str(error))
        self.refresh_board()
    def snapshot(self):
        p=copy.deepcopy(self.profile);p['backend']=self.backend.currentText();p['mappings']=self.read_mapping()
        p['adc']={n:e.text() for n,e in self.adcfields.items()};return validate_profile(p)
    def rebuild(self):
        from testpoint_pinning import initialize_colors
        initialize_colors(self.profile)
        selected=self.boardselect.currentText();self.boardselect.blockSignals(True);self.boardselect.clear()
        self.boardselect.addItems([b['id'] for b in self.profile['boards']]);self.boardselect.setCurrentText(selected if selected in [b['id'] for b in self.profile['boards']] else self.profile['boards'][0]['id']);self.boardselect.blockSignals(False)
        self.table.blockSignals(True);self.table.setRowCount(len(self.profile['mappings']))
        for r,m in enumerate(self.profile['mappings']):
            for c,n in enumerate(('board','testpoint','channel','probe','range')):
                self.table.setItem(r,c,QTableWidgetItem(str(m[n])))
            style={key:m.get(key,'') for key in ('color','linestyle','marker')}
            item=QTableWidgetItem(' · '.join(x for x in style.values() if x) or 'Auto')
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setData(Qt.ItemDataRole.UserRole,style)
            item.setToolTip('Double-click to configure automatic or custom color, line and symbol.')
            if style['color'] and QColor(style['color']).isValid():
                item.setBackground(QBrush(QColor(style['color'])))
            self.table.setItem(r,5,item)
        self.table.blockSignals(False);self.refresh_board()
    def refresh_board(self,*_):
        self.view.board=next((b for b in self.profile['boards'] if b['id']==self.boardselect.currentText()),{})
        try:self.view.mappings=self.read_mapping()
        except ValueError:self.view.mappings=[]
        self.include.blockSignals(True);self.include.setChecked(self.view.board.get('enabled',True));self.include.blockSignals(False)
        for row in range(self.table.rowCount()):self.table.setRowHidden(row,not self.showall.isChecked() and self.table.item(row,0).text()!=self.boardselect.currentText())
        self.view.update();self.sync_overview();self.redraw()
        if hasattr(self,'pico_pinning'):
            self.table.setVisible(self.backend.currentText()!='pico' or self.advanced_pinning.isChecked())
            self.pico_pinning.sync()
    def edit_testpoint_colors(self):
        if self.running or self.pico_pinning.busy():return
        dialog=QDialog(self);dialog.setWindowTitle('Board testpoint colors');layout=QFormLayout(dialog)
        for b in self.profile['boards']:
            for tp in b['testpoints']:
                button=QPushButton(tp.get('color','Choose color'))
                button.setStyleSheet('color: '+tp.get('color','#ffffff'))
                def pick(checked=False,point=tp,widget=button):
                    color=QColorDialog.getColor(QColor(point.get('color','#56B4E9')),dialog,point['name'])
                    if color.isValid():
                        point['color']=color.name();widget.setText(color.name());widget.setStyleSheet('color: '+color.name())
                        self.apply_testpoint_colors()
                button.clicked.connect(pick);layout.addRow(b['id']+' / '+tp['name'],button)
        done=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);done.rejected.connect(dialog.reject);layout.addRow(done);dialog.exec()

    def apply_testpoint_colors(self):
        from testpoint_pinning import point_color
        for row in self.rows:
            color=point_color(self.profile,row['board'],row['testpoint'])
            if color:row['color']=color
        self.refresh_board()
        if hasattr(self,'live_dashboard'):self.live_dashboard.update_dc(self.rows,self.progress.value(),self.progress.maximum())

    def select_point(self,name):
        self.view.selected=name;self.view.update();self.sync_overview()
        for r in range(self.table.rowCount()):
            if self.table.item(r,0).text()==self.boardselect.currentText() and self.table.item(r,1).text()==name:
                self.table.selectRow(r);return
    def fitted_inputs(self):
        from venelin import input_profiles
        path=self.adcfields['config'].text().strip()
        return input_profiles(path or None)

    def input_choices(self):
        if self.backend.currentText()=='pico':return [(c,c) for c in 'ABCD']
        try:profiles=self.fitted_inputs()
        except Exception:return [(f'PMOD{p}_Ch{c}',f'PMOD{p}_Ch{c}') for p in range(1,7) for c in range(8)]
        return [(c,f"{c} · {p['kind']} [{ 'A' if p['kind']=='I' else 'V'}]") for c,p in profiles.items()]

    def modules_dialog(self):
        current=sorted({int(m['channel'][4]) for m in self.read_mapping() if m['channel'].startswith('PMOD')}) or [1,2]
        text,ok=QInputDialog.getText(self,'Available ADC modules','Installed PMOD module numbers (comma-separated):',text=','.join(map(str,current)))
        if not ok:return None
        return [int(x.strip()) for x in text.split(',') if x.strip()]

    def quick_setup(self):
        if self.running:return
        dialog=QDialog(self);dialog.setWindowTitle('Quick multi-board setup');layout=QFormLayout(dialog)
        count=QSpinBox();count.setRange(1,200);count.setValue(len(self.profile['boards']));layout.addRow('Total RD53 boards',count)
        template=QComboBox();template.addItems(['Selected board testpoints / photo','Standard Vref + Vout','Standard Vin + Vref + Vout']);layout.addRow('Use for new boards',template)
        modules=QLineEdit('1,2');layout.addRow('Installed PMOD modules',modules)
        auto=QCheckBox('Assign unused fitted inputs for me');auto.setChecked(self.backend.currentText()=='venelin');layout.addRow(auto)
        hint=QLabel('Existing boards and assignments are preserved. New boards copy a template. Review the proposed wiring before connecting signals.');hint.setWordWrap(True);layout.addRow(hint)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addRow(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        try:
            profile=copy.deepcopy(self.profile);profile['mappings']=self.read_mapping()
            if count.value()<len(profile['boards']):raise ValueError('Use Remove selected board to reduce the board count; existing boards are preserved here.')
            base=copy.deepcopy(self.view.board)
            if template.currentIndex():
                names=['Vref','Vout'] if template.currentIndex()==1 else ['Vin','Vref','Vout']
                base={'image':'','testpoints':[dict(name=n,x=(i+1)/(len(names)+1),y=.7,unit='V') for i,n in enumerate(names)]}
            if count.value()>len(profile['boards']):profile,_=add_boards(profile,count.value()-len(profile['boards']),base)
            if auto.isChecked():
                profile['backend']=self.backend.currentText()
                profile=auto_assign(profile,self.fitted_inputs(),[int(x.strip()) for x in modules.text().split(',') if x.strip()])
            self.profile=profile;self.verified.setChecked(False);self.rebuild()
            self.showall.setChecked(True)
            self.log.appendPlainText('Quick setup created. Review wiring; no physical connections have been switched.')
        except Exception as e:QMessageBox.warning(self,'Setup could not be applied',str(e))

    def add_board(self):
        if self.running:return
        count,ok=QInputDialog.getInt(self,'Add RD53 boards','Number to add (copies selected testpoints and photo):',1,1,200)
        if ok:
            self.profile['mappings']=self.read_mapping();self.profile,added=add_boards(self.profile,count,self.view.board)
            self.verified.setChecked(False);self.rebuild();self.boardselect.setCurrentText(added[0])

    def duplicate_board(self):
        if self.running:return
        self.profile['mappings']=self.read_mapping();self.profile,added=add_boards(self.profile,1,self.view.board)
        self.rebuild();self.boardselect.setCurrentText(added[0]);self.verified.setChecked(False)

    def auto_inputs(self):
        if self.running:return
        try:
            modules=self.modules_dialog()
            if modules is None:return
            profile=copy.deepcopy(self.profile);profile['backend']=self.backend.currentText();profile['mappings']=self.read_mapping()
            self.profile=auto_assign(profile,self.fitted_inputs(),modules);self.rebuild();self.showall.setChecked(True);self.verified.setChecked(False)
        except Exception as e:QMessageBox.warning(self,'Auto-assignment',str(e))

    def enable_board(self,value):
        if self.running:
            self.include.blockSignals(True);self.include.setChecked(self.view.board.get('enabled',True));self.include.blockSignals(False);return
        self.view.board['enabled']=value;self.verified.setChecked(False);self.sync_overview()

    def remove_board(self):
        if self.running:return
        if len(self.profile['boards'])<=1:QMessageBox.information(self,'Keep one board','At least one board is required.');return
        target=self.boardselect.currentText();self.profile['mappings']=self.read_mapping()
        self.profile['boards']=[b for b in self.profile['boards'] if b['id']!=target]
        self.profile['mappings']=[m for m in self.profile['mappings'] if m['board']!=target]
        prune_connections(self.profile)
        self.boardselect.setCurrentText(self.profile['boards'][0]['id']);self.rebuild();self.verified.setChecked(False)

    def remove_testpoint(self):
        if self.running:return
        names=[p['name'] for p in self.view.board.get('testpoints',[])]
        if not names:return
        selected=self.view.selected if self.view.selected in names else names[0]
        name,ok=QInputDialog.getItem(self,'Remove testpoint','Removes its marker and input assignment on this board:',names,names.index(selected),False)
        if ok:
            self.profile['mappings']=self.read_mapping();self.profile=delete_testpoint(self.profile,self.boardselect.currentText(),name)
            self.view.selected='';self.rebuild();self.verified.setChecked(False)

    def import_thesis(self):
        if self.running:return
        path,_=QFileDialog.getOpenFileName(self,'Select downloaded Zorn thesis','','PDF (*.pdf)')
        if not path:return
        try:
            from thesis_import import candidates
            figures=candidates(path)
            if not figures:raise ValueError('No suitable embedded images found; export the board figure as PNG and use Load photo.')
            dialog=QDialog(self);dialog.setWindowTitle('Choose regulator board figure');dialog.resize(750,540);layout=QVBoxLayout(dialog)
            hint=QLabel('Board-related pages are listed first. Select the actual PCB figure; marker positions remain editable.');hint.setWordWrap(True);layout.addWidget(hint)
            items=QListWidget();items.setIconSize(QSize(220,150));layout.addWidget(items)
            for figure in figures:
                pix=QPixmap();pix.loadFromData(figure['data'])
                item=QListWidgetItem(QIcon(pix),f"PDF page {figure['page']} · {figure['width']} × {figure['height']} px");items.addItem(item)
            items.setCurrentRow(0)
            buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
            if dialog.exec()!=QDialog.DialogCode.Accepted:return
            figure=figures[items.currentRow()]
            import hashlib
            folder=Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))/'board-images';folder.mkdir(parents=True,exist_ok=True)
            destination=folder/(hashlib.sha256(figure['data']).hexdigest()[:16]+'.'+figure['extension']);destination.write_bytes(figure['data'])
            self.view.board['image']=str(destination);self.view.board['image_source']=f"{Path(path).name}, PDF page {figure['page']}"
            self.view.update()
        except Exception as e:QMessageBox.warning(self,'PDF import failed',str(e))

    def load_photo(self):
        if self.running:return
        path,_=QFileDialog.getOpenFileName(self,'Board photograph','','Images (*.png *.jpg *.jpeg)')
        if path:self.view.board['image']=str(Path(path).resolve());self.view.update()
    def place_point(self,x,y):
        if self.view.board.get('kind')=='connections':return
        if self.running:return
        name,ok=QInputDialog.getText(self,'Testpoint','Testpoint name (existing name moves its marker):')
        if ok and name.strip():
            point=next((p for p in self.view.board['testpoints'] if p['name']==name.strip()),None)
            if point is None:point={'name':name.strip()};self.view.board['testpoints'].append(point)
            point.update(x=x,y=y)
            from testpoint_pinning import initialize_colors
            initialize_colors(self.profile);self.view.update()
    def add_connection_dialog(self):
        if self.running:return
        if self.backend.currentText()!='venelin':
            QMessageBox.information(self,'Differential input required','Select Venelin / ADC to measure between two nodes. Pico channel grounds are shared.');return
        try:
            fitted=self.fitted_inputs();used={m['channel'] for m in self.read_mapping()}
            choices=[(c,label) for c,label in self.input_choices() if c not in used and fitted[c]['kind']=='dV']
            if not choices:raise ValueError('No unused dV input. Free an input or select another installed PMOD.')
        except Exception as e:QMessageBox.warning(self,'Connection setup',str(e));return
        dialog=QDialog(self);dialog.setWindowTitle('Measure between two nodes');form=QFormLayout(dialog)
        positive=QComboBox();negative=QComboBox();channel=QComboBox()
        for endpoint in endpoints(self.profile):
            positive.addItem(endpoint_label(endpoint),endpoint);negative.addItem(endpoint_label(endpoint),endpoint)
        positive.setCurrentIndex(1 if positive.count()>1 else 0)
        for c,label in choices:channel.addItem(label,c)
        form.addRow('Positive (+) endpoint',positive);form.addRow('Negative (−) endpoint',negative);form.addRow('Physical dV input',channel)
        note=QLabel('Records V(+) − V(−). Wire the two endpoints to this differential input.\nGlobal GND is the reference node you choose in your setup.\nVerify both input pins are within the ADC common-mode and differential limits.\nSoftware does not switch wiring or isolate grounds.');note.setWordWrap(True);form.addRow(note)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);form.addRow(buttons)
        buttons.rejected.connect(dialog.reject)
        def save():
            try:
                profile=copy.deepcopy(self.profile);profile['mappings']=self.read_mapping()
                self.profile=add_connection(profile,positive.currentData(),negative.currentData(),channel.currentData())
                self.verified.setChecked(False);self.rebuild();dialog.accept()
            except Exception as e:QMessageBox.warning(dialog,'Connection setup',str(e))
        buttons.accepted.connect(save);dialog.exec()

    def add_mapping(self):
        if self.running:return
        if self.view.board.get('kind')=='connections':self.add_connection_dialog();return
        b=self.view.board;points=[p['name'] for p in b['testpoints']]
        name,ok=QInputDialog.getItem(self,'Assign input','Testpoint:',points,0,False)
        if not ok:return
        choices=list('ABCD') if self.backend.currentText()=='pico' else [f'PMOD{p}_Ch{c}' for p in range(1,7) for c in range(8)]
        channel,ok=QInputDialog.getItem(self,'Assign input','Measurement input:',choices,0,False)
        if not ok:return
        self.profile['mappings']=self.read_mapping()+[dict(board=b['id'],testpoint=name,channel=channel,probe=1,range=2)];self.rebuild()
    def remove_mapping(self):
        if self.running:return
        row=self.table.currentRow()
        if row>=0:self.table.removeRow(row);self.refresh_board()
    def change_backend(self,name):
        if self.running:return
        self.profile['mappings']=self.read_mapping();self.profile['backend']=name
        if name=='venelin':
            self.fields['sample_rate'].setValue(1000)
            try:self.profile=auto_assign(self.profile,self.fitted_inputs(),[1,2],replace=True)
            except Exception as e:
                self.profile['mappings']=[];self.log.appendPlainText('Use Auto-assign inputs with your installed modules: '+str(e))
        else:
            self.fields['sample_rate'].setValue(1000000)
            for i,m in enumerate(self.profile['mappings']):m['channel']='ABCD'[i%4]
        self.rebuild();self.verified.setChecked(False)
    def save_profile(self):
        if self.running:return
        try:p=self.snapshot()
        except Exception as e:QMessageBox.warning(self,'Invalid mapping',str(e));return
        path,_=QFileDialog.getSaveFileName(self,'Save wiring profile','','JSON (*.json)')
        if path:Path(path).write_text(json.dumps(p,indent=2)+'\n')
    def load_profile(self):
        if self.running:return
        path,_=QFileDialog.getOpenFileName(self,'Load wiring profile','','JSON (*.json)')
        if not path:return
        try:
            p=validate_profile(json.loads(Path(path).read_text()));self.profile=p
            self.backend.blockSignals(True);self.backend.setCurrentText(p['backend']);self.backend.blockSignals(False)
            for n,e in self.adcfields.items():e.setText(p.get('adc',{}).get(n,''))
            self.fields['sample_rate'].setValue(1000 if p['backend']=='venelin' else 1000000)
            self.verified.setChecked(False);self.rebuild()
        except Exception as e:QMessageBox.warning(self,'Profile error',str(e))
    def update_sweep_mode(self):
        """Keep scan settings at stable rows when switching modes."""
        mode=self.sweep_mode.currentText()
        previous=self._last_sweep_mode
        if mode != previous:
            self._plot_max_presets[previous]=self.plot_max.value()
            self._sweep_presets[previous] = {
                key:self.fields[key].value() for key in ('start','stop','step')
            }
        voltage=(mode=='Voltage')
        for key in ('start','stop','step'):
            widget=self.fields[key]
            widget.blockSignals(True)
            widget.setDecimals(4 if voltage else 3)
            widget.setRange(0.0001 if voltage else 0.001,32 if voltage else 10000)
            widget.setSingleStep(0.01 if voltage else 1)
            widget.setValue(self._sweep_presets[mode][key])
            widget.blockSignals(False)
            label=self.scan_form.labelForField(widget)
            if label is not None:
                label.setText(key.capitalize()+(' [V]' if voltage else ' [mA]'))
        maximum_label=self.scan_form.labelForField(self.fields['max_current'])
        if maximum_label is not None:
            maximum_label.setText('Current limit [mA]' if voltage else 'Maximum current [mA]')
        compliance_label=self.scan_form.labelForField(self.fields['voltage_limit'])
        if compliance_label is not None:
            compliance_label.setText('Maximum voltage [V]' if voltage else 'Compliance [V]')
        self.plot_max.blockSignals(True)
        self.plot_max.setRange(.001,32 if voltage else 10000)
        self.plot_max.setDecimals(3)
        self.plot_max.setValue(self._plot_max_presets[mode])
        self.plot_max.blockSignals(False)
        max_label=self.scan_form.labelForField(self.plot_max)
        if max_label is not None:
            max_label.setText('Plot maximum [V]' if voltage else 'Plot maximum [mA]')
        self._last_sweep_mode=mode
        if hasattr(self,'canvas'):
            self.redraw()
        if hasattr(self,'eta'):
            self.reset_eta()

    def start(self):
        if self.load_running():return
        if self.measurements_page.startup_page.is_running():
            QMessageBox.warning(self,'Startup sweep active','Stop the startup sweep first.')
            return
        if hasattr(self,'dg4162_page') and self.dg4162_page.is_running():
            QMessageBox.warning(self,'Rigol sweep active',
                                'Stop the Rigol frequency sweep before starting a Hameg scan.')
            return
        if self.running or getattr(self,'abort_dialog',None):return
        try:
            p=validate_profile(active_profile(self.snapshot()))
            if not self.sim.isChecked() and not self.verified.isChecked():raise ValueError('Check physical wiring and safe limits before a hardware scan')
            voltage_mode=self.sweep_mode.currentText()=='Voltage'
            points=self.fields
            divisor=1 if voltage_mode else 1000
            argv=['--sweep-mode','voltage' if voltage_mode else 'current',
                  '--start',str(points['start'].value()/divisor),'--stop',str(points['stop'].value()/divisor),
                  '--step',str(points['step'].value()/divisor),'--max-current',str(self.fields['max_current'].value()/1000),
                  '--voltage-limit',str(self.fields['voltage_limit'].value())]
            args=parser().parse_args(argv);args.port=self.port.text();args.channel=self.hmp.value();args.name=self.name.text();args.plot_title=self.plot_title.text();args.plot_configuration=self.plot_configuration.text();args.plot_hide_configuration=not self.show_configuration.isChecked();args.plot_hide_difference=not self.show_difference.isChecked();args.plot_max_ma=self._plot_max_presets['Current'] if voltage_mode else self.plot_max.value();args.plot_max_v=self.plot_max.value() if voltage_mode else self._plot_max_presets['Voltage'];args.comments=self.comments.toPlainText()
            for n in ('settle','capture_time','sample_rate'):setattr(args,n,self.fields[n].value())
            args.captures=self.captures.value();args.reverse=self.reverse.isChecked();args.simulate=self.sim.isChecked();args.save_waveforms=self.raw.isChecked()
            from scan import current_points
            count=len(current_points(args.start,args.stop,args.step))*(2 if args.reverse else 1)
            self.progress.setRange(0,count);self.progress.setValue(0);self.rows=[];self.save_plots_button.setEnabled(False);self.redraw();self.running=True
            self.clock=self.new_estimate();self.clock.start(time.monotonic());self.estimate_state='running';self.update_eta();self.sync_overview()
            for card in self.overview.cards.values():card.status.setText('Waiting for data…')
            self.table.setEnabled(False);self.backend.setEnabled(False);self.sweep_mode.setEnabled(False);self.startbtn.setEnabled(False);self.stopbtn.setEnabled(True)
            self.state.setText('SIMULATING' if args.simulate else 'MEASURING');self.log.appendPlainText(json.dumps(p,indent=2))
            self.captured_profile=copy.deepcopy(p);self.captured_probe_corrections={};self.captured_directory=None
            self.worker=Worker(args,p);self.worker.point.connect(self.point);self.worker.done.connect(self.finished);self.worker.start()
            self.live_dashboard.start_dc()
            self.station_tabs.setCurrentIndex(3)
        except Exception as e:QMessageBox.warning(self,'Cannot start',str(e))
    def notes_changed(self):
        if self.running and self.worker:
            try:self.worker.notes.update(self.comments.toPlainText())
            except Exception as e:
                self.log.appendPlainText(f'Could not save comments: {e}')
                self.stop(reason=f'Automatic stop: could not save comments: {e}')

    def stop(self,checked=False,reason=None):
        if not self.worker or not self.running:return
        if self.worker.stop.is_set():return
        # Never delay shutdown while a user is writing a reason.
        self.worker.stop.set();self.state.setText('STOPPING · waiting for safe shutdown');self.stopbtn.setEnabled(False);self.estimate_state='stopping';self.update_eta()
        try:
            self.worker.notes.request_abort('automatic' if reason else 'user')
            if reason:self.worker.notes.abort_reason(reason)
        except Exception as e:self.log.appendPlainText(f'Could not persist abort information: {e}')
        if reason:return
        dialog=AbortReasonDialog(self);self.abort_dialog=dialog;dialog.setWindowTitle('Reason for aborting this scan')
        form=QVBoxLayout(dialog);form.addWidget(QLabel('Shutdown has been requested. Enter a reason to keep with the run data.'))
        edit=QPlainTextEdit();edit.setPlaceholderText('For example: board 3 output unstable, checking wiring');form.addWidget(edit)
        save=QPushButton('Save abort reason');save.setEnabled(False);form.addWidget(save)
        edit.textChanged.connect(lambda:save.setEnabled(bool(edit.toPlainText().strip())))
        notes=self.worker.notes
        def store_reason():
            try:notes.abort_reason(edit.toPlainText())
            except Exception as e:QMessageBox.warning(dialog,'Could not save reason',str(e));return
            self.log.appendPlainText('Abort reason: '+edit.toPlainText().strip());self.abort_dialog=None
            self.startbtn.setEnabled(not self.running);dialog.accept()
        save.clicked.connect(store_reason);dialog.setModal(True);dialog.show()
    def point(self,batch):
        self.rows.extend(batch);self.progress.setValue(self.progress.value()+1)
        self.live_dashboard.update_dc(self.rows,self.progress.value(),self.progress.maximum())
        if self.clock:self.clock.point(time.monotonic())
        self.overview.readings(batch);self.update_eta()
        text=' | '.join(f"{r['board']} {r['testpoint']}: {r['mean']:.5f} {r['unit']} · σ={r['sample_std']:.5g}" for r in batch)
        selected=[r for r in batch if r['board']==self.boardselect.currentText()]
        summary=' | '.join(f"{r['testpoint']}: {r['mean']:.5f} {r['unit']}" for r in selected)
        self.readout.setText(f"{len(batch)} inputs · "+summary);self.readout.setToolTip(text);self.log.appendPlainText(text);self.save_plots_button.setEnabled(bool(self.rows));self.redraw()
    def finished(self,text,ok):
        self.captured_directory=getattr(self.worker,'output_directory',None)
        self.running=False;self.comments.setReadOnly(False);self.startbtn.setEnabled(not bool(getattr(self,'abort_dialog',None)));self.stopbtn.setEnabled(False);self.table.setEnabled(True);self.backend.setEnabled(True);self.sweep_mode.setEnabled(True)
        self.state.setText('COMPLETE' if ok else 'STOPPED / ERROR');self.log.appendPlainText(text)
        self.estimate_state='done' if ok else 'stopped';self.update_eta();self.sync_overview()
        self.readout.setText(text);self.readout.setToolTip(text)
        self.live_dashboard.finished(text,ok)
    def plot_axis_mode(self, rows=None):
        """Use the acquisition's recorded mode, not a later mode-selector edit."""
        rows=self.rows if rows is None else rows
        if rows:
            return 'voltage' if rows[0].get('sweep_mode')=='voltage' else 'current'
        return self.sweep_mode.currentText().lower()

    def plot_limit(self, rows=None):
        mode='Voltage' if self.plot_axis_mode(rows)=='voltage' else 'Current'
        if mode==self.sweep_mode.currentText():
            return self.plot_max.value()
        return self._plot_max_presets[mode]

    def save_plots(self):
        """Save visible up/down sweeps as PNG/PDF without a new measurement."""
        rows = self.rows if self.plotall.isChecked() else [
            r for r in self.rows if r['board'] == self.boardselect.currentText()
        ]
        if not rows:
            QMessageBox.information(self, 'No measurements', 'No measurements to save yet.')
            return
        folder = QFileDialog.getExistingDirectory(self, 'Save plots to folder', 'results')
        if not folder:
            return
        output = Path(folder)
        existing = [f'mapped_voltages_{direction}.{ext}'
                    for direction in ('up', 'down')
                    if any(r['direction'] == direction for r in rows)
                    for ext in ('png', 'pdf')
                    if (output / f'mapped_voltages_{direction}.{ext}').exists()]
        if existing:
            response = QMessageBox.question(
                self, 'Replace existing plots?',
                'These files already exist and would be replaced:\n' +
                '\n'.join(existing) + '\n\nContinue?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if response != QMessageBox.StandardButton.Yes:
                return
        try:
            export_sweeps(
                rows, output, self.plot_title.text(), self.plot_limit(rows),
                self.plot_configuration.text() if self.show_configuration.isChecked() else '',
                show_difference=self.show_difference.isChecked(), color_rows=self.rows)
            QMessageBox.information(self, 'Plots saved', f'PNG and PDF plots saved to:\n{output}')
        except Exception as exc:
            QMessageBox.warning(self, 'Cannot save plots', str(exc))

    def open_measurement_comparison(self):
        from measurement_comparison_gui import MeasurementComparison
        dialog=MeasurementComparison(self);dialog.exec()

    def open_rext_compare(self):
        """Open a read-only Rext comparison for this board's saved scans."""
        from rext_compare_gui import RextCompareWindow
        root = Path('results') / self.name.text().strip()
        if not root.is_dir():
            root = Path('results')
        try:
            viewer = RextCompareWindow(root, self)
            self.history_windows.append(viewer)
            viewer.finished.connect(
                lambda _code, v=viewer:
                self.history_windows.remove(v) if v in self.history_windows else None)
            viewer.show()
        except Exception as exc:
            QMessageBox.warning(self, 'Could not open Rext comparison', str(exc))

    def open_history(self):
        path,_=QFileDialog.getOpenFileName(self,'Open saved run','results','Run data (metadata.json measurements.csv);;JSON/CSV (*.json *.csv)')
        if not path:return
        try:
            viewer=HistoryViewer(path,self)
            self.history_windows.append(viewer)
            viewer.finished.connect(lambda _code,v=viewer:self.history_windows.remove(v) if v in self.history_windows else None)
            viewer.show()
        except Exception as exc:
            QMessageBox.warning(self,'Cannot open saved run',str(exc))

    def redraw(self):
        if not hasattr(self,'canvas'):
            return
        visible=self.rows if self.plotall.isChecked() else [r for r in self.rows if r['board']==self.boardselect.currentText()]
        for direction,figure,canvas in [('up',self.figure,self.canvas),('down',self.down_figure,self.down_canvas)]:
            draw_sweep(figure,visible,direction,self.plot_title.text(),self.plot_limit(self.rows),color_rows=self.rows,configuration=self.plot_configuration.text() if self.show_configuration.isChecked() else "",dark=True,show_difference=self.show_difference.isChecked(),mode_hint=self.plot_axis_mode())
            canvas.setMinimumHeight(260 * len(figure.axes))
            canvas.draw_idle()
    def dg_measurement_profile(self):
        """Read the existing PicoScope mappings from the untouched setup GUI."""
        profile=validate_profile(active_profile(self.snapshot()))
        if profile['backend']!='pico':
            raise ValueError('Select Pico as measurement source on Boards tab')
        return profile

    def change_measurement_mode(self,index):
        previous=getattr(self,'_previous_station_tab',0)
        # Live results remain accessible during acquisition. Block entering
        # the other instrument's control panel during a running experiment.
        if (index==2 and self.running) or (index==1 and self.dg4162_page.is_running()):
            self.station_tabs.blockSignals(True)
            self.station_tabs.setCurrentIndex(previous)
            self.station_tabs.blockSignals(False)
            self.live_dashboard.notes.appendPlainText(
                'Finish the active instrument run before changing measurement controls.')
            return
        self._previous_station_tab=index

    def begin_rigol_live(self):
        self.boardtabs.setEnabled(False)
        self.backend.setEnabled(False)
        self.live_dashboard.dg_spacing=self.dg4162_page.spacing.currentText()
        self.live_dashboard.start_dg()
        self.station_tabs.setCurrentIndex(3)

    def finish_rigol_live(self,message,success):
        self.live_dashboard.finished(message,success)
        self.boardtabs.setEnabled(True)
        self.backend.setEnabled(True)

    def load_running(self):
        return hasattr(self,'measurements_page') and self.measurements_page.load_page.is_running()

    def stop_active_measurement(self):
        if self.load_running():
            self.measurements_page.load_page.stop()
            return
        if self.measurements_page.startup_page.is_running():
            self.measurements_page.startup_page.stop()
        elif self.dg4162_page.is_running():
            self.dg4162_page.stop_run()
        elif self.running:
            self.stop()

    def closeEvent(self,event):
        if self.load_running():
            self.measurements_page.load_page.stop();event.ignore();return
        if self.measurements_page.startup_page.is_running():
            self.measurements_page.startup_page.stop()
            event.ignore()
            return
        if hasattr(self,'dg4162_page') and self.dg4162_page.is_running():
            self.dg4162_page.stop_run()
            QMessageBox.information(
                self, 'DG4162 is stopping',
                'Closing is deferred until the DG4162 output is disabled.')
            event.ignore()
            return
        if getattr(self,'abort_dialog',None):
            self.abort_dialog.raise_();event.ignore();return
        if self.worker and self.worker.isRunning():
            self.stop();self.log.appendPlainText('Close deferred until acquisition stops and supply is disabled.');event.ignore()
        else:event.accept()


if __name__=='__main__':
    app=QApplication(sys.argv);window=Window();window.show();sys.exit(app.exec())





