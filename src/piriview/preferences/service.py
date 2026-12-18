"""One application preference owner; a failed save cannot change active defaults."""

from .models import ApplicationPreferences
from .storage import JsonPreferencesStore, UnsupportedPreferencesVersion


class PreferencesService:
    def __init__(self, store: JsonPreferencesStore | None = None):
        self._store = store
        self._preferences = ApplicationPreferences()
        self.warning = ""
        self._read_only = False
        if store is not None:
            try:
                self._preferences = store.load()
            except UnsupportedPreferencesVersion as error:
                self._read_only = True
                self.warning = f"{error}. Using default preferences; this file will not be overwritten."
            except (OSError, ValueError, TypeError) as error:
                self.warning = f"Could not load preferences: {error}. Using default preferences."

    @property
    def current(self) -> ApplicationPreferences:
        return self._preferences

    def set(self, preferences: ApplicationPreferences) -> None:
        if not isinstance(preferences, ApplicationPreferences):
            raise TypeError("Use validated application preferences")
        if self._read_only:
            raise ValueError(self.warning)
        if self._store is not None:
            self._store.save(preferences)
        self._preferences = preferences
        self.warning = ""
