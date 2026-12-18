"""Statistics task configuration inside the existing Batch Workspace."""
from dataclasses import replace
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QComboBox,
    QListWidget,QListWidgetItem,QTreeWidget,QTreeWidgetItem,QCheckBox,QSpinBox,QDoubleSpinBox,QPushButton,QTableWidget,QTableWidgetItem,
    QFileDialog,QMessageBox,QAbstractItemView,QHeaderView,QTabWidget,QWidget,QScrollArea,QDialogButtonBox,QLineEdit)
from piriview.batch.statistics import StatisticsPlan
from piriview.batch.statistics_selection import discover, freeze_multi_choices
from piriview.quantification.comparison import (ComparisonPlan, CaseComparison, LabelPair,
    ComparisonResult, suggest_pairs)
from piriview.quantification.clinical import ClinicalOptions
from piriview.ui.background import run_batch_task
from piriview.ui.icons import set_button_icon


class BatchStatisticsDialog(QDialog):
    def __init__(self,actions,case_ids,parent=None,*,selected_segmentations=None,accepted_predictions=False):
        super().__init__(parent)
        self.actions=actions;self.batch=actions.batch;self.case_ids=tuple(case_ids);self.job_id=None
        self.choices=discover(self.batch.store,self.case_ids,selected_segmentations)
        self.mapping={choice.case_id:choice.selected_id for choice in self.choices}
        self.selected_segmentations={choice.case_id:({choice.selected_id} if choice.selected_id else set())
                                     for choice in self.choices}
        self._checked_labels={};self._labels_touched=False
        self._legacy_plan=None
        self.setWindowTitle('Batch Workspace · Statistics');self.resize(1080,850)
        self.histogram_bins=None
        layout=QVBoxLayout(self)
        note=QLabel(f'{len(case_ids)} selected case(s). Uses saved checkpoints and explicit channel roles. The live viewer is unchanged. Completed cases are kept for resume.')
        note.setWordWrap(True);layout.addWidget(note)
        from .batch_statistics_options import BatchExportOptions, action
        self.tabs=QTabWidget();layout.addWidget(self.tabs)
        calculation=QWidget();calc_layout=QVBoxLayout(calculation)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(calculation)
        self.tabs.addTab(scroll,'Calculation')
        self.export_options=BatchExportOptions();self.tabs.addTab(self.export_options,'Export')
        self.analysis_type=QComboBox()
        self.analysis_type.addItem('Quantitative statistics','quantitative')
        self.analysis_type.addItem('Segmentation comparison','comparison')
        type_row=QFormLayout();type_row.addRow('Analysis type',self.analysis_type);calc_layout.addLayout(type_row)
        self.comparison_panel=QWidget();comparison_layout=QVBoxLayout(self.comparison_panel)
        comparison_layout.setContentsMargins(0,0,0,0)
        comparison_layout.addWidget(QLabel('Choose Reference (ground truth) and Comparison for each saved case. Map their labels explicitly.'))
        self.comparison_table=QTableWidget(len(self.choices),4)
        self.comparison_table.setHorizontalHeaderLabels(('Case','Reference segmentation','Comparison segmentation','Label pairs'))
        self.comparison_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.comparison_table.setMinimumHeight(190)
        comparison_layout.addWidget(self.comparison_table)
        self.comparison_pairs={};self.comparison_controls={};self.cohort_mappings={}
        for row,choice in enumerate(self.choices):
            self.comparison_table.setItem(row,0,QTableWidgetItem(choice.case_name))
            selectors=[]
            for column in (1,2):
                combo=QComboBox();combo.addItem('Choose segmentation…',None)
                for segment in choice.segmentations:combo.addItem(segment.name,segment.segmentation_id)
                self.comparison_table.setCellWidget(row,column,combo);selectors.append(combo)
            reference,comparison=selectors
            button=QPushButton('Map labels…')
            self.comparison_table.setCellWidget(row,3,button)
            self.comparison_controls[choice.case_id]=(reference,comparison,button)
            reference.currentIndexChanged.connect(lambda _index,cid=choice.case_id:self._comparison_changed(cid))
            comparison.currentIndexChanged.connect(lambda _index,cid=choice.case_id:self._comparison_changed(cid))
            button.clicked.connect(lambda _checked=False,cid=choice.case_id:self._map_comparison(cid))
        self.comparison_table.resizeColumnsToContents()
        self.comparison_table.horizontalHeader().setStretchLastSection(True)
        self.comparison_hint=QLabel();self.comparison_hint.setWordWrap(True)
        comparison_layout.addWidget(self.comparison_hint)
        tolerance_row=QFormLayout()
        self.surface_tolerance=QDoubleSpinBox();self.surface_tolerance.setRange(0,1000)
        self.surface_tolerance.setDecimals(3);self.surface_tolerance.setSuffix(' mm')
        self.surface_tolerance.setToolTip('Choose a tolerance for this run. Zero means exact surface-point agreement. Label pairs can override it in Map labels.')
        tolerance_row.addRow('Surface Dice tolerance for this run',self.surface_tolerance)
        comparison_layout.addLayout(tolerance_row)
        from piriview.quantification.comparison_cohort import ALL_METRICS
        self.comparison_metrics=QListWidget();self.comparison_metrics.setMaximumHeight(85)
        for metric in ALL_METRICS:
            item=QListWidgetItem(metric);item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked);self.comparison_metrics.addItem(item)
        self.comparison_metrics.setToolTip('Metrics to display and summarize. Supporting physical metrics are also retained in provenance.')
        tolerance_row.addRow('Reported metrics',self.comparison_metrics)
        self.micro_summary=QCheckBox('Also calculate pooled / micro overlap (macro is always retained)')
        comparison_layout.addWidget(self.micro_summary)
        self.comparison_run=QPushButton('Run selected cases')
        set_button_icon(self.comparison_run,'stats')
        self.comparison_run.clicked.connect(self.run_new)
        comparison_layout.addWidget(self.comparison_run)
        self.comparison_panel.hide();calc_layout.addWidget(self.comparison_panel)
        form=QFormLayout();calc_layout.addLayout(form)
        self.channels=QListWidget();self.channels.setMaximumHeight(90)
        available=tuple(dict.fromkeys(b.channel_id for identity in case_ids for b in self.batch.store.catalogue.case(identity).bindings))
        for name in available:
            row=QListWidgetItem(name);row.setFlags(row.flags()|Qt.ItemFlag.ItemIsUserCheckable);row.setCheckState(Qt.CheckState.Checked);self.channels.addItem(row)
        self.channels.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.channels.setToolTip('Select channel roles. Drag to order them; source ranges refer to the first two selected channels.')
        form.addRow('Source channel roles (ordered)',self.channels)
        self.saved_tree=QTreeWidget();self.saved_tree.setHeaderHidden(True)
        self.saved_tree.setAccessibleName('Select saved case segmentations and labels')
        self.saved_tree.setToolTip('Check any saved segmentations and labels independently in each case.')
        self.saved_tree.setMinimumHeight(220);self.saved_tree.setMaximumHeight(340)
        self.saved_tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.saved_tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        form.addRow('Saved cases',self.saved_tree)
        self.selection_hint=QLabel();self.selection_hint.setWordWrap(True)
        form.addRow(self.selection_hint)
        self.label_actions=QWidget();label_actions_layout=QHBoxLayout(self.label_actions)
        label_actions_layout.setContentsMargins(0,0,0,0)
        self.check_all_labels=QPushButton('Check all labels');label_actions_layout.addWidget(self.check_all_labels)
        self.clear_labels_button=QPushButton('Clear labels');label_actions_layout.addWidget(self.clear_labels_button)
        label_actions_layout.addStretch(1);form.addRow(self.label_actions)
        self.check_all_labels.clicked.connect(self._check_all_labels)
        self.clear_labels_button.clicked.connect(self._clear_labels)
        self._pressed_tree_check=None
        self.saved_tree.itemPressed.connect(self._record_tree_press)
        self.saved_tree.itemClicked.connect(self._tree_clicked)
        self.saved_tree.itemChanged.connect(self._tree_changed)
        self.legacy_summary=QLabel();self.legacy_summary.setWordWrap(True);self.legacy_summary.hide()
        form.addRow(self.legacy_summary)
        self.new_selection_button=QPushButton('Use saved case tree');self.new_selection_button.hide()
        self.new_selection_button.clicked.connect(self._new_selection)
        form.addRow(self.new_selection_button)
        self.presets=QComboBox();self.presets.addItem('Source-specific defaults',None)
        for preset in self.batch.viewer.statistics.archive.presets:self.presets.addItem(preset.name,preset)
        form.addRow('Statistics preset',self.presets)
        self.scope=QComboBox()
        for title,key in (('Whole volume','volume'),('Specified native slice','native_slice'),('Slice range + per-slice table','native_stack')):self.scope.addItem(title,key)
        form.addRow('Scope',self.scope)
        self.axis=QComboBox()
        for title,key in (('Axial · native mask planes','z'),('Coronal · native mask rows','y'),('Sagittal · native mask columns','x')):self.axis.addItem(title,key)
        form.addRow('Orientation',self.axis)
        self.first=QSpinBox();self.last=QSpinBox()
        for field in (self.first,self.last):field.setRange(1,100000)
        form.addRow('First slice (1-based)',self.first);form.addRow('Last slice (inclusive)',self.last)
        self.form=form
        self.scope.currentIndexChanged.connect(self._scope_changed)
        self.presets.currentIndexChanged.connect(self._preset_changed)
        self._scope_changed()
        self.quant_options=QWidget();options_row=QHBoxLayout(self.quant_options);calc_layout.addWidget(self.quant_options)
        action(options_row,'Metrics and CT/PET options…','preferences',self.configure_calculation)
        action(options_row,'Save calculation preset…','save',self.save_calculation_preset)
        action(options_row,'Open calculation preset…','open',self.load_calculation_preset)
        self.quant_actions=QWidget();actions_row=QHBoxLayout(self.quant_actions);calc_layout.addWidget(self.quant_actions)
        self.run_button=QPushButton('Run selected cases');set_button_icon(self.run_button,'stats');actions_row.addWidget(self.run_button)
        self.copy_settings=QPushButton('Use palette settings');set_button_icon(self.copy_settings,'copy');actions_row.addWidget(self.copy_settings)
        self.reuse_settings=QPushButton('Use saved run settings');set_button_icon(self.reuse_settings,'copy');actions_row.addWidget(self.reuse_settings)
        self.reuse_settings.clicked.connect(self.use_saved_settings)
        self.run_button.clicked.connect(self.run_new);self.copy_settings.clicked.connect(self.use_palette)
        self.metric_ids=self.batch.viewer.user_preferences().statistics_metrics
        self.options=ClinicalOptions();self.automatic=True;self.explicit_preset=None
        self.settings_summary=QLabel('Metric defaults follow each selected source. CT/PET ranges are optional. Native slice numbers refer to each case’s own mask grid.')
        self.settings_summary.setWordWrap(True);calc_layout.addWidget(self.settings_summary)
        self.analysis_type.currentIndexChanged.connect(self._analysis_changed)
        self._analysis_changed()
        history=QHBoxLayout();layout.addLayout(history)
        self.jobs=QComboBox();self.jobs.setMinimumContentsLength(30)
        self.jobs.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        history.addWidget(self.jobs,1)
        self.resume_button=QPushButton('Resume / retry');set_button_icon(self.resume_button,'right');history.addWidget(self.resume_button)
        self.export_button=QPushButton('Export run…');set_button_icon(self.export_button,'save');history.addWidget(self.export_button)
        self.resume_button.clicked.connect(self.resume);self.export_button.clicked.connect(self.export)
        self.jobs.currentIndexChanged.connect(self.show_job)
        self.history_tabs=QTabWidget();self.history_tabs.setMinimumHeight(260);layout.addWidget(self.history_tabs,1)
        self.table=QTableWidget(0,4);self.table.setHorizontalHeaderLabels(('Case','Checkpoint','Status','Reason'))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.history_tabs.addTab(self.table,'Cases')
        self.comparison_results=QTableWidget(0,15)
        self.comparison_results.setHorizontalHeaderLabels(('Case','Reference label','Comparison label',
            'Dice','IoU','Precision','Recall','TP','FP','FN','HD100 (mm)','HD95 (mm)','Surface Dice','Tolerance (mm)','Status'))
        self.comparison_results.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_tabs.addTab(self.comparison_results,'Per-case comparison')
        self.history_tabs.setTabVisible(1,False)
        self.cohort_results=QTableWidget(0,19)
        self.cohort_results.setHorizontalHeaderLabels(('Group','Metric','Aggregation','Tolerance (mm)',
            'Eligible cases','Mean','Median','Sample SD','Min','Max','Pooled value','Reference positive',
            'Both empty','Reference negative / comparison positive','Unavailable','Excluded both empty','Reasons','Failed cases','Case failure reasons'))
        self.cohort_results.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_tabs.addTab(self.cohort_results,'Cohort summary')
        self.history_tabs.setTabVisible(2,False)
        self.message=QLabel();self.message.setWordWrap(True);layout.addWidget(self.message)
        close=QPushButton('Close');set_button_icon(close,'close');close.clicked.connect(self.accept);layout.addWidget(close)
        self._refresh_case_tree()
        self.refresh_jobs()
        if accepted_predictions:
            from piriview.app.batch_statistics import prediction_defaults
            self.analysis_type.setCurrentIndex(self.analysis_type.findData('comparison'))
            for case_id,(reference,comparison) in prediction_defaults(self.choices,selected_segmentations).items():
                for combo,value in zip(self.comparison_controls[case_id][:2],(reference,comparison)):
                    combo.setCurrentIndex(max(0,combo.findData(value)))

    def _analysis_changed(self):
        comparison=self.analysis_type.currentData()=='comparison'
        self.comparison_panel.setVisible(comparison)
        for field in (self.channels,self.saved_tree,self.selection_hint,self.label_actions,
                      self.presets,self.scope,self.axis,self.first,self.last):
            self.form.setRowVisible(field,not comparison)
        if not comparison:self._scope_changed()
        self.quant_options.setVisible(not comparison)
        self.quant_actions.setVisible(not comparison)
        self.settings_summary.setVisible(not comparison)
        self.tabs.setTabVisible(1,not comparison and
            (not hasattr(self,'jobs') or self.jobs.currentData() is None or self.jobs.currentData()['schema_version'] not in (4,6,7)))
        self._comparison_valid()

    def _comparison_changed(self,case_id):
        self.comparison_pairs.pop(case_id,None)
        self.cohort_mappings.pop(case_id,None)
        self._comparison_valid()

    def _comparison_valid(self):
        if not hasattr(self,'comparison_run'):return
        ready=0
        for choice in self.choices:
            reference,comparison,button=self.comparison_controls[choice.case_id]
            valid=bool(reference.currentData() and comparison.currentData() and
                       reference.currentData()!=comparison.currentData())
            button.setEnabled(valid)
            pairs=self.comparison_pairs.get(choice.case_id,())
            button.setText(f'{len(pairs)} label pair(s)…' if pairs else 'Map labels…')
            ready+=bool(valid and pairs)
        self.comparison_run.setEnabled(ready==len(self.choices))
        self.comparison_hint.setText(f'{ready}/{len(self.choices)} cases mapped. Choose two distinct masks and at least one label pair per case.')

    def _map_comparison(self,case_id):
        choice=next(item for item in self.choices if item.case_id==case_id)
        reference,comparison,_=self.comparison_controls[case_id]
        ref=next(item for item in choice.segmentations if item.segmentation_id==reference.currentData())
        other=next(item for item in choice.segmentations if item.segmentation_id==comparison.currentData())
        dialog=ComparisonMappingDialog(ref,other,self.comparison_pairs.get(case_id),self,
                                       cohort_mappings=self.cohort_mappings.get(case_id,()))
        try:
            if dialog.exec()==QDialog.DialogCode.Accepted:
                self.comparison_pairs[case_id]=dialog.pairs()
                self.cohort_mappings[case_id]=dialog.cohort_mapping(case_id)
                self._comparison_valid()
        finally:dialog.deleteLater()

    def comparison_plan(self):
        selections=[]
        for choice in self.choices:
            reference,comparison,_=self.comparison_controls[choice.case_id]
            selections.append(CaseComparison(choice.case_id,reference.currentData(),comparison.currentData(),
                                             self.comparison_pairs.get(choice.case_id,())))
        from piriview.quantification.comparison_cohort import CohortOptions,CohortMapping,default_group
        mappings=[]
        for selection in selections:
            saved={(m.reference_value,m.comparison_value):m for m in self.cohort_mappings.get(selection.case_id,())}
            mappings.extend(saved.get((p.reference_value,p.comparison_value)) or CohortMapping(
                selection.case_id,p.reference_value,p.comparison_value,default_group(p)) for p in selection.pairs)
        metrics=tuple(self.comparison_metrics.item(i).text() for i in range(self.comparison_metrics.count())
                      if self.comparison_metrics.item(i).checkState()==Qt.CheckState.Checked)
        return ComparisonPlan(tuple(selections),surface_tolerance_mm=self.surface_tolerance.value(),
            cohort_options=CohortOptions(tuple(mappings),metrics,self.micro_summary.isChecked()))

    def _scope_changed(self):
        native=self.scope.currentData()!='volume' and self.analysis_type.currentData()!='comparison'
        for field in (self.axis,self.first):self.form.setRowVisible(field,native)
        self.form.setRowVisible(self.last,self.scope.currentData()=='native_stack')

    def _preset_changed(self):
        self.histogram_bins=None
        preset=self.presets.currentData()
        if self.presets.currentIndex()==0:
            self.automatic=True;self.explicit_preset=None
            self.metric_ids=self.batch.viewer.user_preferences().statistics_metrics
            self.options=ClinicalOptions()
            self.settings_summary.setText('Metric defaults follow each selected source. CT/PET ranges are optional.')
        if preset:
            index=self.scope.findData(preset.scope)
            if index<0:
                self.message.setText('Captured planes and saved ROIs need individual case selection; choose a volume/native-slice preset.')
                self.run_button.setEnabled(False);return
            self.scope.setCurrentIndex(index);self.axis.setCurrentIndex(self.axis.findData(preset.axis))
            self.first.setValue(preset.first+1);self.last.setValue(preset.last+1)
        self._selection_changed()

    def _new_selection(self):
        self._legacy_plan=None
        self.legacy_summary.hide();self.new_selection_button.hide()
        self.form.setRowVisible(self.saved_tree,True)
        self.form.setRowVisible(self.selection_hint,True)
        self.form.setRowVisible(self.label_actions,True)
        self._refresh_case_tree()

    def _refresh_case_tree(self,preferred=None):
        if preferred is not None:
            self._checked_labels={key:set(names) for key,names in preferred.items()}
            self._labels_touched=True
        elif not self._labels_touched:
            self._checked_labels=self._default_labels()
        self.saved_tree.blockSignals(True);self.saved_tree.clear()
        for choice in self.choices:
            case=QTreeWidgetItem(self.saved_tree,(choice.case_name,))
            case.setData(0,Qt.ItemDataRole.UserRole,choice.case_id)
            for segment in choice.segmentations:
                selected=segment.segmentation_id in self.selected_segmentations[choice.case_id]
                item=QTreeWidgetItem(case,(segment.name,))
                item.setData(0,Qt.ItemDataRole.UserRole,segment.segmentation_id)
                item.setToolTip(0,'Saved segmentation ID: '+segment.segmentation_id)
                item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(0,Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
                for label in segment.labels:
                    child=QTreeWidgetItem(item,(f'{label.name} · value {label.value}',))
                    child.setData(0,Qt.ItemDataRole.UserRole,label.name)
                    child.setFlags(child.flags()|Qt.ItemFlag.ItemIsUserCheckable)
                    child.setCheckState(0,Qt.CheckState.Checked if selected and label.name in self._checked_labels.get((choice.case_id,segment.segmentation_id),set())
                                        else Qt.CheckState.Unchecked)
                    child.setToolTip(0,'Checking a label also checks its segmentation.')
                if selected:self.saved_tree.expandItem(item)
            self.saved_tree.expandItem(case)
        self.saved_tree.blockSignals(False)
        self._selection_changed()

    def _sync_tree_checks(self):
        if not self._labels_touched:
            self._checked_labels=self._default_labels()
        self.saved_tree.blockSignals(True)
        for index,choice in enumerate(self.choices):
            case=self.saved_tree.topLevelItem(index)
            for seg_index,segment in enumerate(choice.segmentations):
                item=case.child(seg_index)
                selected=segment.segmentation_id in self.selected_segmentations[choice.case_id]
                item.setCheckState(0,Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
                for label_index,label in enumerate(segment.labels):
                    child=item.child(label_index)
                    child.setCheckState(0,Qt.CheckState.Checked if selected and label.name in self._checked_labels.get((choice.case_id,segment.segmentation_id),set())
                                        else Qt.CheckState.Unchecked)
                if selected:self.saved_tree.expandItem(item)
        self.saved_tree.blockSignals(False)
        self._selection_changed()

    def _tree_changed(self,item,column):
        parent=item.parent()
        if parent is None:return
        if parent.parent() is None:
            case_id=parent.data(0,Qt.ItemDataRole.UserRole)
            segment_id=item.data(0,Qt.ItemDataRole.UserRole)
            selected=self.selected_segmentations[case_id]
            key=(case_id,segment_id)
            if item.checkState(0)==Qt.CheckState.Checked:
                selected.add(segment_id)
                self._checked_labels[key]={item.child(i).data(0,Qt.ItemDataRole.UserRole)
                                           for i in range(item.childCount())}
                self.mapping[case_id]=segment_id
            else:
                selected.discard(segment_id)
                self._checked_labels.pop(key,None)
                self.mapping[case_id]=next(iter(selected),None)
            self._labels_touched=True
            self._sync_tree_checks()
        else:
            name=item.data(0,Qt.ItemDataRole.UserRole)
            case_id=parent.parent().data(0,Qt.ItemDataRole.UserRole)
            segment_id=parent.data(0,Qt.ItemDataRole.UserRole)
            names=self._checked_labels.setdefault((case_id,segment_id),set())
            if item.checkState(0)==Qt.CheckState.Checked:
                names.add(name)
                self.selected_segmentations[case_id].add(segment_id)
                self.mapping[case_id]=segment_id
            else:names.discard(name)
            self._labels_touched=True
            self._sync_tree_checks()

    def _record_tree_press(self,item,column):
        self._pressed_tree_check=(item,item.checkState(0)) if item.parent() is not None else None

    def _tree_clicked(self,item,column):
        pressed=self._pressed_tree_check
        self._pressed_tree_check=None
        if (pressed is not None and pressed[0] is item and item.flags() & Qt.ItemFlag.ItemIsEnabled
                and item.checkState(0)==pressed[1]):
            item.setCheckState(0,Qt.CheckState.Unchecked if pressed[1]==Qt.CheckState.Checked
                               else Qt.CheckState.Checked)

    def _check_all_labels(self):
        self._checked_labels=self._default_labels()
        self._labels_touched=True;self._sync_tree_checks()

    def _clear_labels(self):
        self._checked_labels.clear();self._labels_touched=True;self._sync_tree_checks()

    def _default_labels(self):
        return {(choice.case_id,segment.segmentation_id):{label.name for label in segment.labels}
                for choice in self.choices for segment in choice.segmentations
                if segment.segmentation_id in self.selected_segmentations[choice.case_id]}

    def _selected_labels(self):
        return tuple(sorted({name for names in self._selected_by_case().values() for name in names}))

    def _selected_by_case(self):
        result={}
        for choice in self.choices:
            result[choice.case_id]=tuple(sorted({name for segment in choice.segmentations
                if segment.segmentation_id in self.selected_segmentations[choice.case_id]
                for name in self._checked_labels.get((choice.case_id,segment.segmentation_id),set())
                if name in {label.name for label in segment.labels}}))
        return result

    def _selection_changed(self):
        complete=sum(bool(value) for value in self.selected_segmentations.values())
        if complete<len(self.choices):
            hint=f'Check saved segmentations and labels per case · {complete}/{len(self.choices)} resolved.'
        elif any(not labels for labels in self._selected_by_case().values()):
            hint='Check at least one label in each selected case.'
        else:
            hint=f'{complete}/{len(self.choices)} cases resolved · each segmentation uses its own checked labels.'
        self.selection_hint.setText(hint)
        self.check_all_labels.setEnabled(complete==len(self.choices))
        if hasattr(self,'run_button'):
            valid=self._legacy_plan is not None or (complete==len(self.choices) and
                all(self._selected_by_case().values()))
            preset=self.presets.currentData()
            allowed=self.presets.currentIndex()==0 or (preset is not None and
                     preset.scope in ('volume','native_slice','native_stack'))
            self.run_button.setEnabled(valid and allowed)

    def plan(self,*,for_settings=False):
        preset=self.presets.currentData() or self.explicit_preset
        if preset:
            if preset.scope not in ('volume','native_slice','native_stack'):raise ValueError('Captured planes cannot be reused across patients')
            preset=replace(preset,scope=self.scope.currentData(),axis=self.axis.currentData(),first=self.first.value()-1,last=max(self.first.value(),self.last.value())-1)
        if self._legacy_plan is not None and not for_settings:
            labels=self._legacy_plan.labels
            segmentation_name=self._legacy_plan.segmentation_name
            selections=()
        else:
            labels=self._selected_labels()
            segmentation_name=''
            selections=() if for_settings else freeze_multi_choices(
                self.choices,self.selected_segmentations,self._checked_labels)
            if for_settings and not labels:labels=('Calculation settings',)
        return StatisticsPlan(tuple(self.channels.item(i).text() for i in range(self.channels.count()) if self.channels.item(i).checkState()==Qt.CheckState.Checked),
            labels,segmentation_name,self.scope.currentData(),self.axis.currentData(),self.first.value()-1,
            self.last.value()-1 if self.scope.currentData()=='native_stack' else self.first.value()-1,
            self.metric_ids,self.automatic,self.options.record(),preset,self.histogram_bins,selections)

    def use_palette(self):
        try:
            palette=self.actions.window.statistics_palette
            bindings=palette._bindings()
            kind=palette.scope.currentData()
            if kind not in ('volume','native_slice','native_stack'):raise ValueError('Capture a separate plane/ROI for each case; use whole volume or native indices for a batch preset')
            self.scope.setCurrentIndex(self.scope.findData(kind));self.axis.setCurrentIndex(self.axis.findData(palette.axis.currentData()))
            self.first.setValue(palette.first_slice.value());self.last.setValue(palette.last_slice.value())
            self.metric_ids=tuple(m.metric_id for m in bindings[0].volume.metrics)
            self.options=palette.clinical.options();self.automatic=False
            self.histogram_bins=bindings[0].histogram.bin_count if bindings[0].histogram else None
            self.explicit_preset=next((p for p in self.batch.viewer.statistics.archive.presets if p.preset_id==palette.presets.currentData()),None)
            self.presets.blockSignals(True)
            self.presets.setCurrentIndex(0)
            self.presets.blockSignals(False)
            self.settings_summary.setText(f'Copied {len(self.metric_ids)} explicit measurements and range settings from the palette. Channel and label mappings remain those shown above.')
        except (ValueError,KeyError) as error:QMessageBox.warning(self,'Statistics settings',str(error))

    def use_saved_settings(self):
        record=self.jobs.currentData()
        if not record:return
        if record['schema_version'] in (4,6,7):
            QMessageBox.warning(self,'Statistics settings','Comparison selections are recorded in this job; create a new comparison to change them.')
            return
        plan=StatisticsPlan.from_record(record['plan'])
        if plan.case_selections and any(
            self.batch.store.catalogue.case(row['case_id']).current.file_id!=row['checkpoint_file_id']
            or self.batch.store.catalogue.case(row['case_id']).current.sha256!=row['checkpoint_sha256']
            for row in record['cases'] if row['case_id'] in self.case_ids):
            QMessageBox.warning(self,'Statistics settings',
                'A saved case checkpoint changed. Review new segmentation and label selections for a new run.');return
        self.apply_plan(plan)

    def apply_plan(self,plan,*,include_selection=True):
        available={self.channels.item(i).text() for i in range(self.channels.count())}
        if not set(plan.channels)<=available:
            QMessageBox.warning(self,'Statistics settings','The selected cases do not provide every saved channel role. Review the source mappings.');return
        if include_selection and plan.case_selections:
            if tuple(dict.fromkeys(item.case_id for item in plan.case_selections))!=self.case_ids:
                QMessageBox.warning(self,'Statistics settings',
                    'Saved case set differs from the current selection. Review the per-case segmentation mapping.');return
            mapping={case_id:{item.segmentation_id for item in plan.case_selections if item.case_id==case_id}
                     for case_id in self.case_ids}
            try:
                case_labels={(item.case_id,item.segmentation_id):tuple(label.name for label in item.labels)
                             for item in plan.case_selections}
                if freeze_multi_choices(self.choices,mapping,case_labels)!=plan.case_selections:
                    raise ValueError('Saved label values or names changed')
            except ValueError as error:
                QMessageBox.warning(self,'Statistics settings',str(error)+'; review the saved cases.');return
            self.selected_segmentations=mapping
            self.mapping={case_id:next(iter(ids),None) for case_id,ids in mapping.items()}
            self._legacy_plan=None
            self.legacy_summary.hide();self.new_selection_button.hide()
            self.form.setRowVisible(self.saved_tree,True)
            self.form.setRowVisible(self.selection_hint,True)
            self.form.setRowVisible(self.label_actions,True)
            self._refresh_case_tree(case_labels)
        elif include_selection:
            self._legacy_plan=plan
            self.form.setRowVisible(self.saved_tree,False)
            self.form.setRowVisible(self.selection_hint,False)
            self.form.setRowVisible(self.label_actions,False)
            self.legacy_summary.setText('Legacy saved selection: '+(plan.segmentation_name or 'case template target')+
                ' · '+', '.join(plan.labels)+'. This uses the original literal-name rules. '
                'Use the saved case tree to start a new per-case identity selection.')
            self.legacy_summary.show();self.new_selection_button.show()
        remaining=tuple(self.channels.item(i).text() for i in range(self.channels.count()) if self.channels.item(i).text() not in plan.channels)
        self.channels.clear()
        for name in (*plan.channels,*remaining):
            item=QListWidgetItem(name);item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if name in plan.channels else Qt.CheckState.Unchecked);self.channels.addItem(item)
        self.scope.setCurrentIndex(self.scope.findData(plan.scope));self.axis.setCurrentIndex(self.axis.findData(plan.axis))
        self.first.setValue(plan.first+1);self.last.setValue(plan.last+1)
        self.metric_ids=plan.metric_ids;self.options=ClinicalOptions.from_record(plan.clinical_options)
        self.automatic=plan.automatic_metrics;self.explicit_preset=plan.preset;self.histogram_bins=plan.histogram_bins
        self.presets.blockSignals(True)
        if plan.preset:
            index=next((i for i in range(self.presets.count()) if self.presets.itemData(i)==plan.preset),-1)
            if index<0:self.presets.addItem(plan.preset.name,plan.preset);index=self.presets.count()-1
            self.presets.setCurrentIndex(index)
        else:self.presets.setCurrentIndex(0)
        self.presets.blockSignals(False)
        self._selection_changed()
        self.settings_summary.setText('Calculation settings loaded. Review channels, saved selections and native indices before starting a new run.')

    def refresh_jobs(self,selected=None):
        self.jobs.blockSignals(True);self.jobs.clear()
        for record in self.batch.statistics_jobs():
            done=sum(c['status']=='succeeded' for c in record['cases'])
            label=('[Comparison] ' if record['schema_version'] in (4,6,7) else '')+f'{record["created_by"]["recorded_at"]} · {done}/{len(record["cases"])} complete'
            if record['schema_version']==7:
                from piriview.batch.statistics import job_path,cohort_history
                for created,snapshot in cohort_history(job_path(self.batch.store,record['job_id'])):
                    self.jobs.addItem('[Segmentation comparison] '+created+f" · {len(record['cases'])} cases",
                                      {**record,'_snapshot_digest':snapshot})
                if not any(self.jobs.itemData(i)['job_id']==record['job_id'] for i in range(self.jobs.count())):
                    self.jobs.addItem(label,record)
            else:self.jobs.addItem(label,record)
        if selected:self.jobs.setCurrentIndex(max(0,next((i for i in range(self.jobs.count()) if self.jobs.itemData(i)['job_id']==selected),0)))
        self.jobs.blockSignals(False);self.show_job()

    def show_job(self):
        record=self.jobs.currentData();self.job_id=record['job_id'] if record else None
        self.tabs.setTabVisible(1,self.analysis_type.currentData()!='comparison' and
                                (record is None or record['schema_version'] not in (4,6,7)))
        self.resume_button.setEnabled(record is not None);self.export_button.setEnabled(record is not None)
        self.reuse_settings.setEnabled(record is not None and record['schema_version'] not in (4,6,7))
        try:
            from piriview.app.batch_statistics import export_metric_choices
            metrics=run_batch_task(self,'Reading saved metric choices…',lambda cancel:export_metric_choices(self.batch.store,self.job_id,cancel)) if record else ()
            self.export_options.set_available(metrics)
        except (ValueError,OSError) as error:
            self.export_options.set_available(())
            self.message.setText(str(error))
        snapshot=None;self.history_tabs.setTabVisible(2,False);self.cohort_results.setRowCount(0)
        if record and record['schema_version']==7:
            from piriview.batch.statistics import job_path,read_cohort
            snapshot=read_cohort(job_path(self.batch.store,record['job_id']),record.get('_snapshot_digest'),record=record)
            if snapshot:record={**record,'cases':snapshot['cases']}
        cases=record['cases'] if record else ()
        self.table.setRowCount(len(cases))
        for r,case in enumerate(cases):
            for c,value in enumerate((case['case_name'],case['checkpoint_file_id'][:10],case['status'],case['reason'])):
                self.table.setItem(r,c,QTableWidgetItem(value))
        self.table.resizeColumnsToContents();self.table.horizontalHeader().setStretchLastSection(True)
        self.history_tabs.setTabVisible(1,record is not None and record['schema_version'] in (4,6,7))
        self.comparison_results.setRowCount(0)
        if record is not None and record['schema_version'] in (4,6,7):
            from piriview.batch.statistics import job_path, read_result
            from piriview.app.batch_statistics import comparison_freshness
            states=run_batch_task(self,'Checking saved comparison inputs…',lambda cancel:
                {c['case_id']:comparison_freshness(self.batch.store,c,cancel) for c in record['cases']})
            descriptions=[]
            for case_index,case in enumerate(record['cases']):
                state=states[case['case_id']]
                self.table.item(case_index,2).setText(case['status']+' · '+state)
                if not case['run_id']:continue
                result=read_result(job_path(self.batch.store,record['job_id']),case)
                descriptions.append(result.reference.name+' → '+result.comparison.name)
                for pair in result.pairs:
                    by_id={m.metric_id:m for m in pair.metrics}
                    values=[case['case_name'],pair.pair.reference_name,pair.pair.comparison_name]
                    keys=('dice','iou','precision','recall','tp_count','fp_count','fn_count','hd100_mm','hd95_mm','surface_dice')
                    reported=snapshot['plan']['cohort_options']['metric_ids'] if snapshot else keys
                    values.extend('—' if key not in reported or key not in by_id or by_id[key].value is None else str(by_id[key].value)
                                  for key in keys)
                    values.append('—' if pair.surface_tolerance_mm is None else str(pair.surface_tolerance_mm))
                    status_label={'both_empty_agreement':'Both empty — agreement',
                                  'reference_only':'Reference only',
                                  'comparison_only':'Comparison only',
                                  'both_present':'Both present','unavailable':'Unavailable'}[pair.status]
                    values.append(status_label+' · '+state)
                    index=self.comparison_results.rowCount();self.comparison_results.insertRow(index)
                    for column,value in enumerate(values):
                        cell=QTableWidgetItem(value)
                        if 3<=column<13 and value=='—':
                            metric=by_id.get(keys[column-3])
                            cell.setToolTip('Not selected for reporting' if keys[column-3] not in reported else 'Not calculated in this historical run' if metric is None else 'Unavailable: '+str(metric.reason))
                        self.comparison_results.setItem(index,column,cell)
            self.comparison_results.resizeColumnsToContents()
            self.comparison_results.horizontalHeader().setStretchLastSection(True)
            if snapshot:
                keys=('group','metric_id','aggregation','tolerance_mm','eligible_count','mean','median','sd','minimum',
                      'maximum','pooled_value','reference_positive','both_empty','reference_negative_comparison_positive',
                      'unavailable_count','excluded_both_empty','reasons','failed_case_count','failure_reasons')
                self.cohort_results.setRowCount(len(snapshot['summaries']))
                for row,summary in enumerate(snapshot['summaries']):
                    for col,key in enumerate(keys):
                        value=summary[key]
                        cell=QTableWidgetItem('—' if value is None else str(value))
                        if key=='sd':cell.setToolTip(summary['sd_reason'])
                        self.cohort_results.setItem(row,col,cell)
                self.cohort_results.resizeColumnsToContents();self.history_tabs.setTabVisible(2,True)
            self.table.resizeColumnsToContents()
            self.history_tabs.setCurrentIndex(2 if snapshot else 1)
            labels=tuple(dict.fromkeys(p['reference_name']+' → '+p['comparison_name'] for c in record['plan']['case_selections'] for p in c['pairs']))
            title=' · '.join(dict.fromkeys(descriptions))+' · '+', '.join(labels)+' · '+', '.join(sorted(set(states.values())))
            self.jobs.setItemText(self.jobs.currentIndex(),'[Segmentation comparison] '+(snapshot['created_at'] if snapshot else record['created_by']['recorded_at'])+
                f" · {len(cases)} cases · "+title)
            self.jobs.setItemData(self.jobs.currentIndex(),title,Qt.ItemDataRole.ToolTipRole)
            self.message.setText('Retained comparison: '+title+'. Saved values and cohort summaries never recalculate on reopen or export.')
            return
        if record:
            plan=StatisticsPlan.from_record(record['plan'])
            selection=(f'{len(plan.case_selections)} saved segmentation/label group(s)' if plan.case_selections else
                       plan.segmentation_name or 'Legacy case template target')
            self.message.setText('Saved run: '+', '.join(plan.channels)+' · '+selection+' · '+', '.join(plan.labels)+' · '+plan.scope)

    def run_new(self):
        try:
            if self.batch.active and not self.actions.save():return
            plan=self.comparison_plan() if self.analysis_type.currentData()=='comparison' else self.plan()
            self.job_id=self.batch.create_statistics_job(self.case_ids,plan)
            self._execute()
        except (ValueError,OSError) as error:QMessageBox.warning(self,'Batch statistics',str(error))

    def _execute(self):
        job_id=self.job_id
        try:
            run_batch_task(self,'Calculating saved cases…',lambda cancel,report:self.batch.run_statistics_job(job_id,cancel,report),with_progress=True)
        finally:self.refresh_jobs(job_id)

    def resume(self):
        if not self.job_id:return
        try:self._execute()
        except (ValueError,OSError) as error:QMessageBox.warning(self,'Batch statistics',str(error))

    def configure_calculation(self):
        from .batch_statistics_options import CalculationOptionsDialog
        try:
            dialog=CalculationOptionsDialog(self.plan(for_settings=True),self)
            try:
                if dialog.exec()!=QDialog.DialogCode.Accepted:return
                metrics,options,automatic,bins=dialog.values
                self.presets.blockSignals(True);self.presets.setCurrentIndex(0);self.presets.blockSignals(False)
                self.explicit_preset=None;self.metric_ids=metrics;self.options=options
                self.automatic=automatic;self.histogram_bins=bins
                self.settings_summary.setText(('Source-specific defaults' if automatic else f'{len(metrics)} explicit metrics')+
                    f'; {bins} recorded histogram bins. CT/PET calibration remains case-specific.')
            finally:dialog.deleteLater()
        except (ValueError,OSError) as error:QMessageBox.warning(self,'Calculation settings',str(error))

    def save_calculation_preset(self):
        from .batch_statistics_options import preset_file
        try:preset_file(self,self.plan(for_settings=True),kind='calculation')
        except ValueError as error:QMessageBox.warning(self,'Calculation preset',str(error))

    def load_calculation_preset(self):
        from .batch_statistics_options import preset_file
        plan=preset_file(self,kind='calculation')
        if plan is not None:self.apply_plan(plan,include_selection=False)

    def export(self):
        if not self.job_id:return
        from piriview.quantification.exporting import ExportCancelled
        try:
            record=self.jobs.currentData()
            if record is not None and record['schema_version'] in (4,6,7):
                kind='Excel workbook (*.xlsx);;CSV package (*.zip)'
                path,selected=QFileDialog.getSaveFileName(self,'Export saved comparison',
                    'batch-comparison.xlsx',kind)
                if not path:return
                format_='xlsx' if '*.xlsx' in selected else 'csv_zip'
                path=str(Path(path).with_suffix('.xlsx' if format_=='xlsx' else '.zip'))
                overwrite=Path(path).exists()
                if overwrite and QMessageBox.question(self,'Replace export?',f'Replace {Path(path).name}?')!=QMessageBox.StandardButton.Yes:return
                run_batch_task(self,'Exporting saved comparison…',lambda cancel:
                    self.batch.export_statistics_job(self.job_id,path,format_,overwrite=overwrite,cancel=cancel,
                        snapshot_digest=record.get('_snapshot_digest')))
                self.message.setText('Exported '+Path(path).name+' from the saved comparison results.')
                return
            profile=self.export_options.value()
            if profile.layout=='per_case':
                path,_=QFileDialog.getSaveFileName(self,'New folder for per-case statistics','batch-statistics','New folder (*)',options=QFileDialog.Option.DontConfirmOverwrite)
                if not path:return
                overwrite=False
            else:
                kind='CSV package (*.zip)' if profile.format=='csv_zip' else 'Excel workbook (*.xlsx)'
                suffix='.zip' if profile.format=='csv_zip' else '.xlsx'
                path,kind=QFileDialog.getSaveFileName(self,'Export batch statistics','batch-statistics'+suffix,kind)
                if not path:return
                format_='csv_zip' if '*.zip' in kind else 'xlsx'
                profile=replace(profile,format=format_)
                path=str(Path(path).with_suffix('.zip' if format_=='csv_zip' else '.xlsx'))
                overwrite=Path(path).exists()
                if overwrite and QMessageBox.question(self,'Replace export?',f'Replace {Path(path).name}?')!=QMessageBox.StandardButton.Yes:return
            run_batch_task(self,'Exporting exact saved statistics…',lambda cancel:self.batch.export_statistics_job(
                self.job_id,path,profile.format,overwrite=overwrite,cancel=cancel,profile=profile))
            self.message.setText('Exported '+Path(path).name+'. Saved values were not recalculated. Cases includes failures and exclusions.')
        except ExportCancelled:self.message.setText('Export cancelled; no partial output was published.')
        except (ValueError,OSError) as error:QMessageBox.warning(self,'Batch statistics export',str(error))


class ComparisonMappingDialog(QDialog):
    """Reviewable explicit label pairs; suggestions never hide manual choices."""
    def __init__(self,reference,comparison,saved=None,parent=None,*,cohort_mappings=()):
        super().__init__(parent)
        self.reference=reference;self.comparison=comparison
        self.saved_cohort={(m.reference_value,m.comparison_value):m for m in cohort_mappings}
        self.setWindowTitle('Map comparison labels');self.resize(1150,460)
        layout=QVBoxLayout(self)
        note=QLabel('Choose both labels for each pair. Add pairs as needed; only complete pairs are compared. Labels may be reused in different pairs. Review cohort groups: the same exact group combines cases with equal weight; each case may use a group once. Blank uses the exact pair names shown.')
        note.setWordWrap(True);layout.addWidget(note)
        self.table=QTableWidget(0,5)
        self.table.setHorizontalHeaderLabels(('Reference label','Comparison label','','Tolerance (mm)','Cohort group'))
        layout.addWidget(self.table)
        if saved:
            for pair in saved:self._add_pair(pair.reference_value,pair.comparison_value,pair.tolerance_mm)
        else:
            for ref_value,comparison_value in suggest_pairs(reference.labels,comparison.labels).items():
                self._add_pair(ref_value,comparison_value)
        if not self.table.rowCount():self._add_pair()
        header=self.table.horizontalHeader()
        for column in (0,1,4):header.setSectionResizeMode(column,QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2,QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3,QHeaderView.ResizeMode.ResizeToContents)
        self.add_pair_button=QPushButton('Add label pair')
        self.add_pair_button.clicked.connect(lambda _checked=False:self._add_pair())
        layout.addWidget(self.add_pair_button)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept_mapping);buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _add_pair(self,reference_value=None,comparison_value=None,tolerance_mm=None):
        if self.table.rowCount()>=128:
            QMessageBox.warning(self,'Comparison label mapping','At most 128 label pairs per case')
            return
        row=self.table.rowCount();self.table.insertRow(row)
        for column,labels,title,value in ((0,self.reference.labels,'Choose Reference label…',reference_value),
                                          (1,self.comparison.labels,'Choose Comparison label…',comparison_value)):
            selector=QComboBox();selector.addItem(title,None)
            for label in labels:selector.addItem(f'{label.name} · value {label.value}',label.value)
            if value is not None:
                index=selector.findData(value)
                if index>0:selector.setCurrentIndex(index)
            self.table.setCellWidget(row,column,selector)
        remove=QPushButton('Remove')
        remove.clicked.connect(lambda _checked=False,button=remove:self._remove_pair(button))
        self.table.setCellWidget(row,2,remove)
        tolerance=QDoubleSpinBox();tolerance.setDecimals(3);tolerance.setRange(-1,1000)
        tolerance.setSpecialValueText('Use run tolerance');tolerance.setSuffix(' mm')
        tolerance.setToolTip('Optional tolerance override for this label pair. Use run tolerance inherits the run-level value.')
        tolerance.setValue(-1 if tolerance_mm is None else tolerance_mm)
        self.table.setCellWidget(row,3,tolerance)
        group=QLineEdit()
        saved=self.saved_cohort.get((reference_value,comparison_value))
        if saved:group.setText(saved.group)
        group.setToolTip('Exact group name used across cases. Different groups stay separate. Blank uses the exact Reference → Comparison names.')
        self.table.setCellWidget(row,4,group)
        ref_combo=self.table.cellWidget(row,0);cmp_combo=self.table.cellWidget(row,1)
        def hint():
            names=[]
            for combo,labels in ((ref_combo,self.reference.labels),(cmp_combo,self.comparison.labels)):
                names.append(next((l.name for l in labels if l.value==combo.currentData()),'?'))
            group.setPlaceholderText(' → '.join(names))
        ref_combo.currentIndexChanged.connect(hint);cmp_combo.currentIndexChanged.connect(hint);hint()

    def _remove_pair(self,button):
        for row in range(self.table.rowCount()):
            if self.table.cellWidget(row,2) is button:
                self.table.removeRow(row)
                break
        if not self.table.rowCount():self._add_pair()

    def pairs(self):
        refs={label.value:label for label in self.reference.labels}
        targets={label.value:label for label in self.comparison.labels}
        selected=[]
        for row in range(self.table.rowCount()):
            ref_value=self.table.cellWidget(row,0).currentData()
            target_value=self.table.cellWidget(row,1).currentData()
            if ref_value is None and target_value is None:continue
            if ref_value is None or target_value is None:
                raise ValueError('Choose both labels in each pair, or remove the incomplete row')
            reference,target=refs[ref_value],targets[target_value]
            tolerance=self.table.cellWidget(row,3).value()
            selected.append(LabelPair(reference.name,reference.value,target.name,target.value,
                                      None if tolerance<0 else tolerance))
        if not selected:
            raise ValueError('Map at least one label pair')
        if len({(p.reference_value,p.comparison_value) for p in selected})!=len(selected):
            raise ValueError('Remove duplicate label pairs')
        return tuple(selected)

    def cohort_mapping(self,case_id):
        from piriview.quantification.comparison_cohort import CohortMapping,CohortOptions,default_group
        pairs={(p.reference_value,p.comparison_value):p for p in self.pairs()}
        suggestions=suggest_pairs(self.reference.labels,self.comparison.labels)
        rows=[]
        for row in range(self.table.rowCount()):
            key=tuple(self.table.cellWidget(row,c).currentData() for c in (0,1))
            if key not in pairs:continue
            saved=self.saved_cohort.get(key)
            origin=saved.origin if saved else 'semantic_suggestion_confirmed' if suggestions.get(key[0])==key[1] else 'manual'
            group=self.table.cellWidget(row,4).text().strip() or default_group(pairs[key])
            rows.append(CohortMapping(case_id,*key,group,origin))
        CohortOptions(tuple(rows))
        return tuple(rows)

    def _accept_mapping(self):
        try:self.pairs();self.cohort_mapping('0'*32)
        except ValueError as error:QMessageBox.warning(self,'Comparison label mapping',str(error))
        else:self.accept()
