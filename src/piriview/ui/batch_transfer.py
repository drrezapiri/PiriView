"""Explicit known-account matching for portable Batch project imports."""
from uuid import UUID
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox,
    QHeaderView, QLabel, QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from piriview.batch.portable_project import map_import_team
from piriview.ui.icons import set_button_icon


class PortableProjectUsersDialog(QDialog):
    def __init__(self, catalogue, user, profiles, parent=None):
        super().__init__(parent)
        self.catalogue, self.user, self.profiles = catalogue, user, tuple(profiles)
        map_import_team(catalogue, user, local_profiles=self.profiles)
        self.setWindowTitle('Import project — match users')
        layout = QVBoxLayout(self)
        notice = QLabel(
            'Match each exported team member to a PiriView account known on this computer.\n'
            'Choose “Leave unassigned” to omit a member. Missing accounts must sign in here first.\n'
            f'You ({user.username}) will own this copy as Administrator; Reviewer assignments need another account.\n'
            'Matching global account IDs may be suggested. Confirm every choice; names alone never select a match.')
        notice.setTextFormat(Qt.TextFormat.PlainText)
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.table = QTableWidget(len(catalogue.members), 4)
        self.table.setHorizontalHeaderLabels(('Exported user', 'Role', 'Assigned cases', 'Known account'))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        profiles_by_id = {p.user_id: p for p in self.profiles}
        profiles_by_id[user.user_id] = user
        ordered_profiles = sorted(profiles_by_id.values(), key=lambda p: (p.username.casefold(), p.user_id))
        self.choices = []
        for row, member in enumerate(catalogue.members):
            item = QTableWidgetItem(member.user.username)
            item.setToolTip('Exported project member')
            self.table.setItem(row, 0, item)
            self.table.setItem(row, 1, QTableWidgetItem(member.roles[0].title()))
            allocation = catalogue.assignment_for('account', member.user.user_id)
            count = len(allocation.case_ids) if allocation else 0
            self.table.setItem(row, 2, QTableWidgetItem(str(count)))
            choice = QComboBox()
            choice.setAccessibleName('Receiving account for ' + member.user.username)
            choice.addItem('Choose account…', '')
            choice.addItem('Leave unassigned', None)
            for profile in ordered_profiles:
                if member.roles == ('reviewer',) and profile.user_id == user.user_id:
                    continue
                choice.addItem(profile.username, profile.user_id)
            try:
                exact_global = str(UUID(member.user.user_id)) == member.user.user_id
            except (TypeError, ValueError):
                exact_global = False
            if exact_global and member.user.user_id != user.user_id:
                match = choice.findData(member.user.user_id)
                if match >= 0:
                    choice.setCurrentIndex(match)
            self.table.setCellWidget(row, 3, choice)
            self.choices.append(choice)
        layout.addWidget(self.table)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        proceed = buttons.button(QDialogButtonBox.StandardButton.Ok)
        proceed.setText('Use matches')
        proceed.setToolTip('Import roles and case assignments using the confirmed account matches')
        proceed.setAccessibleName('Use selected user matches')
        set_button_icon(proceed, 'save')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(860, 420)

    def user_mapping(self):
        mapping = {member.user.user_id: choice.currentData()
                   for member, choice in zip(self.catalogue.members, self.choices)}
        if any(value == '' for value in mapping.values()):
            raise ValueError('Choose an account or Leave unassigned for every exported user')
        map_import_team(self.catalogue, self.user, mapping, self.profiles)
        return mapping

    def accept(self):
        try:
            self.user_mapping()
        except ValueError as error:
            QMessageBox.warning(self, 'Match imported users', str(error))
            return
        super().accept()
