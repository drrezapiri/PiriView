"""Assignment Management presentation; BatchStore remains the allocation owner."""

from html import escape

from PySide6.QtCore import QItemSelectionModel, QTimer, Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from piriview.ui.icons import set_button_icon
from piriview.ui.background import run_batch_task, run_import_task


def assignee_tooltip(labels):
    return '<span>' + escape(', '.join(labels) or 'Unassigned') + '</span>'


class PendingRecipientDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Add pending Reviewer')
        layout = QFormLayout(self)
        self.name = QLineEdit()
        self.name.setAccessibleName('Pending recipient name')
        self.email = QLineEdit()
        self.email.setAccessibleName('Pending recipient email')
        layout.addRow('Name', self.name)
        layout.addRow('Email', self.email)
        layout.addRow(QLabel('This local placeholder sends no email and grants no access.'))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)


class ReturnedAssignmentDialog(QDialog):
    """One review for masks, conflicts and comments before a single Batch commit."""

    def __init__(self, review, parent=None):
        super().__init__(parent)
        self.review = review
        self.setWindowTitle('Review returned assignment')
        layout = QVBoxLayout(self)
        manifest = review.package.manifest
        title = QLabel(f'Returned assignment — {review.reviewer_name}\n'
            f'{len(review.cases)} case(s), validated against this Batch project')
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setWordWrap(True); layout.addWidget(title)
        hint = QLabel('Choose Include case or Skip case. Skipping excludes its segmentations, '
                      'fields and comments. Unassigned cases stay unassigned.')
        hint.setWordWrap(True); layout.addWidget(hint)
        if review.pending_claim is not None:
            notice = QLabel('The invited email matches this verified account. Gathering a case will '
                            'accept the invitation and link this assignment to the Reviewer’s account.')
            notice.setWordWrap(True); layout.addWidget(notice)
        elif not review.reviewer_current:
            layout.addWidget(QLabel('This account no longer has a Reviewer role in this project.'))
        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(('Case / Reviewer segmentation', 'Return', 'Gather action'))
        self.tree.setColumnWidth(0, 350)
        self.tree.setAccessibleName('Returned segmentation selections')
        layout.addWidget(self.tree, 1)
        self.mask_controls = {}
        self.field_controls = {}
        self.case_controls = {}
        self._new_case_ids = {r.record['case_id'] for r in review.cases
                             if r.record['return_revision'] > r.latest}
        for result in review.cases:
            record, case = result.record, result.current
            cid = record['case_id']
            prior = f' · gathered through {result.latest}' if result.latest else ''
            assignment_state = '' if result.currently_assigned else ' · Not currently assigned'
            root = QTreeWidgetItem(self.tree, (case.name,
                f'Return revision {record["return_revision"]}{prior}{assignment_state}', ''))
            root.setToolTip(1, root.text(1))
            root.setExpanded(True)
            include = QComboBox()
            include.setAccessibleName(f'Include or skip returned case {case.name}')
            include.addItem('Include case', True)
            include.addItem('Skip case', False)
            self.tree.setItemWidget(root, 2, include)
            self.case_controls[cid] = include
            for mask in result.document.masks:
                item = QTreeWidgetItem(root, (mask.name, 'Reviewer-owned', ''))
                choices = QComboBox()
                previous = result.existing.get(mask.segmentation_id)
                if previous:
                    choices.addItem('Update existing', 'update')
                    choices.addItem('Keep both', 'keep_both')
                else:
                    choices.addItem('Gather new', 'new')
                choices.addItem('Skip', 'skip')
                if record['return_revision'] <= result.latest:
                    choices.setEnabled(False)
                    choices.setCurrentIndex(choices.findData('skip'))
                elif result.latest and previous is None:
                    # Newer returns include whole cases. A copy skipped earlier
                    # must require a fresh Administrator selection to gather.
                    choices.setCurrentIndex(choices.findData('skip'))
                self.tree.setItemWidget(item, 2, choices)
                self.mask_controls[(cid, mask.segmentation_id)] = choices
            baseline = {f['field_id']: f['value'] for f in record['baseline_fields']}
            returned = {f['field_id']: f['value'] for f in record['fields']}
            current = {f.field_id: f.value for f in case.current.fields}
            definitions = {f.field_id: f.name for f in parent.store.catalogue.definition.case_fields}
            for fid in result.conflicts:
                item = QTreeWidgetItem(root, (
                    f'Field: {definitions.get(fid, fid)}',
                    f'Baseline: {baseline.get(fid)!s} · Reviewer: {returned.get(fid)!s} '
                    f'· Current: {current.get(fid)!s}', ''))
                choice = QComboBox()
                choice.addItem('Resolve conflict…', None)
                choice.addItem('Use reviewer value', 'reviewer')
                choice.addItem('Keep current value', 'current')
                choice.addItem('Skip', 'skip')
                self.tree.setItemWidget(item, 2, choice)
                self.field_controls[(cid, fid)] = choice
            if record['comments']:
                QTreeWidgetItem(root, (f'{len(record["comments"])} Reviewer comment(s)',
                    'Append without duplicates', ''))
            include.currentIndexChanged.connect(lambda _, cid=cid: self._case_selection_changed(cid))
            self._case_selection_changed(cid)
        self.tree.resizeColumnToContents(1)
        row = QHBoxLayout()
        all_button = QPushButton('Select all segmentations')
        all_button.clicked.connect(lambda: self._all(False))
        clear_button = QPushButton('Clear all segmentations')
        clear_button.clicked.connect(lambda: self._all(True))
        row.addWidget(all_button); row.addWidget(clear_button)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Gather selected')
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(900, 650)

    def _all(self, skip):
        for choice in self.mask_controls.values():
            if choice.isEnabled():
                choice.setCurrentIndex(choice.findData('skip') if skip else 0)

    def _case_selection_changed(self, cid):
        enabled = self.case_controls[cid].currentData() and cid in self._new_case_ids
        for controls in (self.mask_controls, self.field_controls):
            for (case_id, _), choice in controls.items():
                if case_id == cid:
                    choice.setEnabled(enabled)

    def selected_cases(self):
        return tuple(cid for cid, choice in self.case_controls.items() if choice.currentData())

    def decisions(self):
        return ({key: choice.currentData() for key, choice in self.mask_controls.items()
                 if choice.isEnabled()},
                {key: choice.currentData() for key, choice in self.field_controls.items()
                 if choice.isEnabled()})


class AssignmentManagementWindow(QDialog):
    """One window for recipients and current case allocations."""

    def __init__(self, store, parent=None, *, manage_team=None, initial_case_ids=(),
                 confirm_upgrade=None, resolve_account=None, reload_store=None):
        super().__init__(parent)
        store.require('admin')
        self.store = store
        self.manage_team = manage_team
        self.confirm_upgrade = confirm_upgrade
        self.resolve_account = resolve_account
        self.reload_store = reload_store
        self.account_status = {}
        self._accounts_checked = False
        self.initial_case_ids = set(initial_case_ids)
        self.setWindowTitle('Assignment Management')
        layout = QVBoxLayout(self)
        explanation = QLabel(
            'Select cases and one or more recipients, then assign or unassign them. '
            'Account registration and project invitation acceptance are shown separately.')
        explanation.setWordWrap(True)
        layout.addWidget(explanation)

        layout.addWidget(QLabel('Team and recipients'))
        self.recipients = QTableWidget(0, 5)
        self.recipients.setHorizontalHeaderLabels(
            ('Recipient', 'Account state', 'Role', 'Assigned cases', 'Project invitation'))
        self.recipients.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.recipients.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.recipients.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.recipients.setAccessibleName('Assignment recipients')
        self.recipients.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.recipients.horizontalHeader().setMinimumSectionSize(95)
        self.recipients.setColumnWidth(3, 125)
        self.recipients.setColumnWidth(1, 175)
        self.recipients.setColumnWidth(4, 170)
        layout.addWidget(self.recipients)

        account_row = QHBoxLayout()
        self.account_notice = QLabel('Account status is checked online when this window opens.')
        self.account_notice.setTextFormat(Qt.TextFormat.PlainText)
        self.account_notice.setWordWrap(True)
        account_row.addWidget(self.account_notice, 1)
        self.accounts_button = QPushButton('Refresh accounts')
        set_button_icon(self.accounts_button, 'check')
        self.accounts_button.setToolTip('Reload the project team and invitations, then check invited accounts online')
        self.accounts_button.setAccessibleName('Refresh recipient account status')
        self.accounts_button.setEnabled(callable(resolve_account) or callable(reload_store))
        self.accounts_button.clicked.connect(self.refresh_accounts)
        account_row.addWidget(self.accounts_button)
        layout.addLayout(account_row)

        team_row = QHBoxLayout()
        self.team_button = QPushButton('Manage verified team…')
        set_button_icon(self.team_button, 'edit')
        self.team_button.setToolTip('Add registered accounts or change project roles')
        self.team_button.setAccessibleName('Manage verified project team')
        self.team_button.setEnabled(manage_team is not None)
        self.team_button.clicked.connect(self.open_team)
        team_row.addWidget(self.team_button)
        self.pending_button = QPushButton('Add pending Reviewer…')
        set_button_icon(self.pending_button, 'add')
        self.pending_button.setToolTip('Create a named local placeholder with an email address')
        self.pending_button.setAccessibleName('Add pending Reviewer')
        self.pending_button.clicked.connect(self.add_pending)
        team_row.addWidget(self.pending_button)
        self.remove_button = QPushButton('Remove recipient…')
        set_button_icon(self.remove_button, 'remove')
        self.remove_button.setToolTip('Revoke the selected recipient and clear their current allocations')
        self.remove_button.setAccessibleName('Remove assignment recipient')
        self.remove_button.clicked.connect(self.remove_recipient)
        team_row.addWidget(self.remove_button)
        team_row.addStretch()
        layout.addLayout(team_row)

        handout_row = QHBoxLayout()
        self.handout_button = QPushButton('Create/Update handout…')
        set_button_icon(self.handout_button, 'assignment')
        self.handout_button.setToolTip('Create a complete, unencrypted handout for one selected Reviewer')
        self.handout_button.clicked.connect(self.create_handout)
        handout_row.addWidget(self.handout_button)
        self.handout_revision = QLabel('Select a Reviewer to see the last reserved handout revision')
        handout_row.addWidget(self.handout_revision)
        handout_row.addStretch()
        layout.addLayout(handout_row)
        layout.addWidget(QLabel('Returns and gather'))
        return_row = QHBoxLayout()
        self.import_return_button = QPushButton('Import returned assignment…')
        set_button_icon(self.import_return_button, 'assignment')
        self.import_return_button.clicked.connect(self.import_return)
        return_row.addWidget(self.import_return_button)
        return_row.addStretch()
        layout.addLayout(return_row)
        self.recipients.itemSelectionChanged.connect(self.update_handout_revision)

        layout.addWidget(QLabel('Case allocation'))
        self.cases = QTableWidget(0, 2)
        self.cases.setHorizontalHeaderLabels(('Case', 'Assigned to'))
        self.cases.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.cases.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.cases.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.cases.setAccessibleName('Cases for assignment')
        self.cases.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.cases.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.cases.horizontalHeader().setStretchLastSection(False)
        self.cases.setColumnWidth(0, 450)
        self.cases.setColumnWidth(1, 360)
        layout.addWidget(self.cases)
        allocation_row = QHBoxLayout()
        self.assign_button = QPushButton('Assign selected cases')
        set_button_icon(self.assign_button, 'check')
        self.assign_button.setToolTip('Add all selected recipients to all selected cases in one save')
        self.assign_button.setAccessibleName('Assign selected cases to selected recipients')
        self.assign_button.clicked.connect(lambda: self.change_allocation('add'))
        allocation_row.addWidget(self.assign_button)
        self.unassign_button = QPushButton('Unassign selected cases')
        set_button_icon(self.unassign_button, 'remove')
        self.unassign_button.setToolTip('Remove all selected recipients from all selected cases in one save')
        self.unassign_button.setAccessibleName('Unassign selected cases from selected recipients')
        self.unassign_button.clicked.connect(lambda: self.change_allocation('remove'))
        allocation_row.addWidget(self.unassign_button)
        allocation_row.addStretch()
        layout.addLayout(allocation_row)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.resize(870, 700)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._accounts_checked:
            self._accounts_checked = True
            QTimer.singleShot(0, self._check_accounts_on_open)

    def _check_accounts_on_open(self):
        if self.isVisible():
            self.refresh_accounts()

    def refresh_accounts(self):
        """Read registration status through AUTH-C; never infer acceptance or access."""
        if callable(self.reload_store):
            try:
                latest = self.reload_store()
                if latest.catalogue.definition.project_id != self.store.catalogue.definition.project_id:
                    raise ValueError('A different project is now open; reopen Assignment Management')
                latest.require('admin')
                self.store = latest
            except Exception as error:
                self.account_notice.setText(f'Could not refresh project recipients: {error}')
                return
        invitations = tuple(i for i in self.store.catalogue.invitations if i.accepted_by is None)
        self.account_status = {}
        if not invitations:
            self.account_notice.setText('No outstanding project invitations.')
        elif not callable(self.resolve_account):
            self.account_notice.setText('Sign in online to check invited accounts.')
        else:
            self.accounts_button.setEnabled(False)
            try:
                self.account_status = run_import_task(self, 'Checking invited accounts…',
                    lambda: {i.email: self.resolve_account(i.email) for i in invitations},
                    title='Recipient accounts')
                self.account_notice.setText(
                    'Account status checked. Import a Reviewer’s return to accept their handout invitation.')
            except Exception:
                self.account_notice.setText(
                    'Account status unavailable. Sign in online and choose Refresh accounts to retry.')
            finally:
                self.accounts_button.setEnabled(True)
        self.refresh()

    def selected_cases(self):
        return tuple(self.cases.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
                     for index in self.cases.selectionModel().selectedRows())

    def selected_recipients(self):
        return tuple(self.recipients.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
                     for index in self.recipients.selectionModel().selectedRows())

    def refresh(self):
        selected_cases = set(self.selected_cases()) | self.initial_case_ids
        selected_recipients = set(self.selected_recipients())
        catalogue = self.store.catalogue
        selected_recipients.update(('account', i.accepted_by.user_id)
            for i in catalogue.invitations if i.accepted_by is not None
            and ('pending', i.invitation_id) in selected_recipients)
        people = [(('account', catalogue.definition.owner.user_id),
                   catalogue.definition.owner.username,
                   'Legacy profile' if catalogue.definition.owner.user_id.startswith('local:')
                   else 'Verified account', 'Administrator')]
        people.extend((('account', m.user.user_id), m.user.username,
                       'Verified account' if not m.user.user_id.startswith('local:') else 'Legacy profile',
                       m.roles[0].title()) for m in catalogue.members)
        people.extend((('pending', i.invitation_id), i.name or i.email,
                       ('Account status not checked' if i.email not in self.account_status else
                        'Verified account' if self.account_status[i.email] is not None else
                        'No verified account'), i.role.title())
                      for i in catalogue.invitations if i.accepted_by is None)
        invitations = {i.invitation_id: i for i in catalogue.invitations if i.accepted_by is None}
        if not invitations:
            self.account_notice.setText('No outstanding project invitations.')
        self.recipients.clearSelection()
        self.recipients.setRowCount(len(people))
        for row, (key, name, state, role) in enumerate(people):
            item = QTableWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.recipients.setItem(row, 0, item)
            self.recipients.setItem(row, 1, QTableWidgetItem(state))
            if key[0] == 'pending':
                invitation = invitations[key[1]]
                account = self.account_status.get(invitation.email)
                self.recipients.item(row, 1).setToolTip(assignee_tooltip(
                    (invitation.email, account.username) if account is not None else (invitation.email,)))
            self.recipients.setItem(row, 4, QTableWidgetItem(
                'Awaiting acceptance' if key[0] == 'pending' else '—'))
            self.recipients.setItem(row, 2, QTableWidgetItem(role))
            allocation = catalogue.assignment_for(*key)
            self.recipients.setItem(row, 3, QTableWidgetItem(
                str(len(allocation.case_ids) if allocation else 0)))
            if key in selected_recipients:
                self.recipients.selectionModel().select(self.recipients.model().index(row, 0),
                    QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        self.cases.clearSelection()
        self.cases.setRowCount(len(catalogue.cases))
        for row, case in enumerate(catalogue.cases):
            item = QTableWidgetItem(case.name)
            item.setData(Qt.ItemDataRole.UserRole, case.case_id)
            self.cases.setItem(row, 0, item)
            assigned = QTableWidgetItem(catalogue.assignee_summary(case.case_id))
            assigned.setToolTip(assignee_tooltip(catalogue.assignee_labels(case.case_id)))
            self.cases.setItem(row, 1, assigned)
            if case.case_id in selected_cases:
                self.cases.selectionModel().select(self.cases.model().index(row, 0),
                    QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        self.initial_case_ids.clear()
        self.update_handout_revision()

    def update_handout_revision(self):
        chosen = self.selected_recipients()
        if len(chosen) != 1:
            self.handout_revision.setText('Select one Reviewer for a handout')
            return
        allocation = self.store.catalogue.assignment_for(*chosen[0])
        if allocation is None:
            self.handout_revision.setText('No handout created')
            return
        from piriview.batch.package_io import MAX_PACKAGE_MANIFEST, _read_json
        ledger = self.store.data_root / 'assignments' / allocation.assignment_id / 'handout.json'
        try:
            number = _read_json(ledger, MAX_PACKAGE_MANIFEST, 'handout revision')['reserved'] if ledger.exists() else 0
            self.handout_revision.setText(f'Last reserved handout revision: {number}' if number
                                         else 'No handout created')
        except Exception:
            self.handout_revision.setText('Handout revision ledger needs inspection')

    def create_handout(self):
        chosen = self.selected_recipients()
        if len(chosen) != 1:
            QMessageBox.information(self, 'Assignment handout', 'Select one Reviewer.')
            return
        from piriview.ui.assignment_workspace import create_handout
        if create_handout(self, self.store, chosen[0]) is not None:
            self.update_handout_revision()

    def import_return(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, 'Import returned assignment', '',
                                              'PiriView Assignment (*.piriassignment)')
        if not path:
            return
        try:
            from piriview.batch.assignment_gather import review_return, gather_return
            digest = self.store.digest
            review = run_import_task(self, 'Validating Reviewer return against Batch sources…',
                lambda: review_return(self.store, path, resolve_account=self.resolve_account),
                title='Import returned assignment')
            dialog = ReturnedAssignmentDialog(review, self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            selected = dialog.selected_cases()
            if not selected:
                QMessageBox.information(self, 'No cases gathered', 'All returned cases were skipped.')
                return
            masks, fields = dialog.decisions()
            run_batch_task(self, 'Gathering returned Reviewer work…',
                lambda cancel: gather_return(self.store, path, mask_choices=masks,
                    field_choices=fields, case_ids=selected, expected_digest=digest,
                    resolve_account=self.resolve_account, expected_return_sha256=review.sha256))
            self.refresh()
            QMessageBox.information(self, 'Assignment gathered',
                'Reviewer masks, resolved fields and comments were gathered into the Batch case.')
        except Exception as error:
            QMessageBox.warning(self, 'Returned assignment not gathered', str(error))

    def open_team(self):
        if self.manage_team is not None:
            self.manage_team()
            self.refresh_accounts()

    def upgrade(self):
        if self.store.legacy_schema is None:
            return False
        if self.confirm_upgrade is None:
            raise ValueError('Legacy project requires explicit migration confirmation')
        return self.confirm_upgrade()

    def add_pending(self):
        dialog = PendingRecipientDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                upgrade = self.upgrade()
                if upgrade is None:
                    return
                self.store.add_pending_recipient(dialog.name.text(), dialog.email.text(),
                                                 upgrade_legacy=upgrade)
                self.refresh_accounts()
            except Exception as error:
                QMessageBox.warning(self, 'Pending recipient not added', str(error))

    def remove_recipient(self):
        selected = self.selected_recipients()
        if len(selected) != 1:
            QMessageBox.information(self, 'Remove recipient', 'Select one recipient to remove.')
            return
        key = selected[0]
        catalogue = self.store.catalogue
        if key == ('account', catalogue.definition.owner.user_id):
            QMessageBox.information(self, 'Remove recipient', 'The project creator cannot be removed.')
            return
        allocation = catalogue.assignment_for(*key)
        count = len(allocation.case_ids) if allocation else 0
        row = self.recipients.selectionModel().selectedRows()[0].row()
        name = self.recipients.item(row, 0).text()
        role = self.recipients.item(row, 2).text().lower()
        message = f'Remove {name} from the project?'
        if count:
            message += f' Their {count} current case assignment(s) will be cleared.'
        message += ' Existing checkpoints and historical attribution will remain.'
        warning = QMessageBox(QMessageBox.Icon.Warning, 'Remove assignment recipient',
                              message, parent=self)
        warning.setTextFormat(Qt.TextFormat.PlainText)
        remove = warning.addButton(
            f'Remove {role} and unassign current cases' if key[0] == 'account'
            else 'Remove pending recipient and unassign current cases',
            QMessageBox.ButtonRole.DestructiveRole)
        warning.addButton(QMessageBox.StandardButton.Cancel)
        warning.exec()
        if warning.clickedButton() is not remove:
            return
        try:
            upgrade = self.upgrade()
            if upgrade is None:
                return
            if key[0] == 'pending':
                invitations = tuple(i for i in catalogue.invitations if i.invitation_id != key[1])
                self.store.update_members(catalogue.members, invitations=invitations,
                                          upgrade_legacy=upgrade)
            else:
                members = tuple(m for m in catalogue.members if m.user.user_id != key[1])
                self.store.update_members(members, upgrade_legacy=upgrade)
            self.refresh()
        except Exception as error:
            QMessageBox.warning(self, 'Recipient not removed', str(error))

    def change_allocation(self, mode):
        case_ids, recipients = self.selected_cases(), self.selected_recipients()
        if not case_ids or not recipients:
            QMessageBox.information(self, 'Case allocation', 'Select cases and recipients first.')
            return
        try:
            upgrade = self.upgrade()
            if upgrade is None:
                return
            self.store.allocate_cases(case_ids, recipients, mode=mode, upgrade_legacy=upgrade)
            self.refresh()
        except Exception as error:
            QMessageBox.warning(self, 'Case allocation unchanged', str(error))
