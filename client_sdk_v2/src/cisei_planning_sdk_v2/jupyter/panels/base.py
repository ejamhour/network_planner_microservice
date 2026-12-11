"""Shared notebook presentation and action scheduling; no planning policy."""
import asyncio
from html import escape
import ipywidgets as widgets
from IPython.display import display


class BasePlanningPanel:
    """Base for workflow panels implementing run(action) and _buttons().

    Subclasses own workflow state, settings, actions and saved-result recovery.
    Rendering changes widget models directly, so background work updates the
    correct tab even after the user navigates elsewhere.
    """
    def _ipython_display_(self):
        display(self.widget)

    def _click(self, action):
        if self.busy or self.buttons[action].disabled:
            return
        try:
            self.task = asyncio.get_running_loop().create_task(self.run(action))
        except RuntimeError:
            self.status.value = 'Use this panel inside a running Jupyter kernel.'

    @staticmethod
    def _checked(report):
        if report.get('valid') is False:
            raise ValueError('; '.join(i.get('message', i.get('code', 'Operation failed'))
                                      for i in report.get('issues', [])) or 'Operation failed')
        return report

    def _render(self, index, view):
        if hasattr(view, 'widget'):
            widget = view.widget
        elif hasattr(view, '_repr_html_'):
            widget = widgets.HTML(value=view._repr_html_())
        else:
            widget = widgets.HTML(value=escape(str(view)))
        self.views[index].children = (widget,)
