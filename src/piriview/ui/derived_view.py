"""Small addressed presentation contract used by specialized collage adapters.

Adapters do not replace Nav2 or register medical datasets. The underlying ordinary
cell remains intact. A registered adapter supplies pixels and handles ordinary
screen display intentions, while source-plane tools see no original slice frame.
"""
from typing import Protocol


class DerivedViewAdapter(Protocol):
    source_id: str
    transform: object
    window_level: tuple
    def present(self,viewport): ...
    def change_view(self,action,x,y,steps): ...
    @property
    def display_identity(self): ...
    def set_window(self,center,width): ...
    def reset_window(self): ...
    def step(self,steps): ...
