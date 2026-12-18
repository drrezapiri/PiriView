"""The existing Viewer is the default workspace; it needs no contextual page."""


class StandardWorkspace:
    def create_tools(self, context, parent):
        return None

    def activate(self):
        pass

    def deactivate(self):
        pass
