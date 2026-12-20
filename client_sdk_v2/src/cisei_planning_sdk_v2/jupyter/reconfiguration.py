"""Jupyter controls for server-validated installed-network decisions."""
from copy import deepcopy
from html import escape
import hashlib
import json
from .._preferred_tree import PreferredTree

from IPython.display import display
import ipywidgets as w


class ReconfigurationPanel:
    def __init__(self, study, layout, *, connectivity=None):
        self.connectivity = deepcopy(connectivity)
        self.study, self.layout = study, layout
        self.snapshot = {name: study.files[name].read_bytes() for name in ("result.json", "evaluation.json")}
        diagnosis = json.loads(self.snapshot["evaluation.json"])["installed"]
        raw = self.snapshot["result.json"]
        if hashlib.sha256(raw).hexdigest() != diagnosis["result_sha256"]:
            raise ValueError("Run diagnosis again for the current solution")
        self.tree = tree = PreferredTree(study.path.name, json.loads(raw), diagnosis)
        self.graph = study.show_topology(layout=layout)
        self.link = w.Dropdown(options=[(f"{e['src_site']} → {e['dst_site']}", k)
                                        for k, e in tree.edges.items() if e["kind"] == "rf"],
                               layout=w.Layout(width="420px"))
        toggle = w.Button(description="Selecionar / desfazer", disabled=not self.link.options)
        toggle.on_click(self._toggle)
        self.canvas = w.Output()
        self.selected = {}
        self.mode = w.ToggleButtons(options=[("Somente enlace", "link"), ("Subárvore", "subtree")])
        self.repeaters = w.SelectMultiple(description="Repetidores", layout=w.Layout(width="420px"))
        self.selection = w.HTML()
        self.confirm = w.Checkbox(description="Revisei a prévia e confirmo a seleção", indent=False)
        self.status = w.HTML()
        self.save = w.Button(description="Confirmar e salvar", button_style="primary", disabled=True)
        self.save.on_click(self._save)
        self.confirm.observe(self._enable, names="value")
        self._updating = False
        self.repeaters.observe(self._changed, names="value")
        actions = []
        for text, action in [("Usar sugestões", "suggest"), ("Limpar", "clear")]:
            button = w.Button(description=text)
            button.on_click(lambda _, a=action: self._edit(a))
            actions.append(button)
        self.widget = w.VBox([self.mode, w.HBox([self.link, toggle]), w.HBox(actions),
                              self.repeaters, self.selection, self.canvas, self.confirm, self.save, self.status])
        self._edit("clear")
    def show(self):
        display(self.widget)

    def _enable(self, _):
        self.save.disabled = not (self.confirm.value and self.selected and self.preview)

    def _requests(self):
        return [dict(link_id=k, mode=v) for k, v in self.selected.items()]

    def _changed(self, _):
        if not self._updating:
            self._edit("refresh")

    def _toggle(self, _):
        key = self.link.value
        if self.tree.edges.get(key, {}).get("kind") != "rf":
            return
        if self.selected.get(key) == self.mode.value:
            del self.selected[key]
        else:
            self.selected[key] = self.mode.value
        self._edit("toggle")

    def _edit(self, action):
        self.confirm.value = False
        self.save.disabled = True
        self.status.value = ""
        self._updating = True
        try:
            if action == "clear":
                self.selected.clear()
            elif action == "suggest":
                for key in self.tree.suggestions:
                    self.selected.setdefault(key, "link")
            self.preview = self.tree.preview(self.selected, self.repeaters.value)
            if self.connectivity is not None:
                self.preview["connectivity"] = deepcopy(self.connectivity)
            impact = self.preview["impact"]
            if action != "refresh":
                self.repeaters.options = impact["eligible_repeater_devices"]
                self.repeaters.value = tuple(impact["removed_devices"])
            self.repeaters.layout.display = "" if self.repeaters.options else "none"
            lines = [escape(k) + (" · subárvore" if v == "subtree" else " · enlace")
                     for k, v in self.selected.items()]
            self.selection.value = (f"<b>{len(self.preview['suggestions'])} sugestões de revisão</b><br>"
                + "<br>".join(lines) + f"<p>Enlaces a retirar: {len(impact['removed_links'])} · "
                f"preservados: {len(impact['preserved_links'])} · rádios a retirar: {len(impact['removed_devices'])} · "
                f"interfaces a reconectar: {len(impact['floating_interfaces'])}</p>"
                + "Rádios protegidos na subárvore: " + escape(", ".join(impact["protected_devices"]) or "—"))
            if self.connectivity is not None:
                rules = escape(json.dumps(self.connectivity, indent=2, ensure_ascii=False))
                self.selection.value += f"<details><summary>Regras de conectividade</summary><pre>{rules}</pre></details>"
            self.graph._payload["network"]["review"] = impact
            self.canvas.outputs = ()
            self.canvas.append_display_data(self.graph)
        except Exception as exc:
            self.preview = None
            self.selection.value = ""
            self.status.value = escape(str(exc))
        finally:
            self._updating = False

    def _save(self, _):
        if self.save.disabled or not self.confirm.value:
            return
        try:
            self.save.disabled = True
            if any(self.study.files[k].read_bytes() != v for k, v in self.snapshot.items()):
                raise ValueError("O diagnóstico mudou. Abra a revisão novamente.")
            self.study.confirm_reconfiguration(self._requests(), self.preview,
                                               repeater_devices=self.repeaters.value)
            self.status.value = "Seleção salva em reconfiguration.json."
        except Exception as exc:
            self.status.value = escape(str(exc))
        finally:
            self.confirm.value = False
