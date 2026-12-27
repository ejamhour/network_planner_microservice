"""Interactive antenna installation study using only public project operations."""
import asyncio
from datetime import datetime, timezone
from html import escape

import ipywidgets as w

from .base import BasePlanningPanel
from ..feedback import error_message
from ..metric_progress import activity


def _table(headers, rows):
    def cell(v):
        return escape(f"{v:.3f}" if isinstance(v, float) else str(v))
    head = "".join(f"<th>{cell(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell(v)}</td>" for v in row) + "</tr>" for row in rows)
    return ('<div style="max-height:440px;overflow:auto"><table style="width:100%">'
            f'<thead style="position:sticky;top:0;background:#164758;color:white"><tr>{head}</tr></thead>'
            f'<tbody>{body}</tbody></table></div>')


class AntennaPlanningPanel(BasePlanningPanel):
    '''Independent Graph placement actions on an activated project.'''

    steps = {
        "reference": ("Consultar ganhos iniciais", "graph.prepare_metric_inputs(placement_level=0)"),
        "compare": ("Comparar ganhos", "graph.prepare_metric_inputs(placement_level=...)"),
        "point": ("Propor direcionais", "graph.tune_directional_antennas(adjust_downtilt=True)"),
        "apply_point": ("Aplicar direcionais", "graph.apply_directional_antennas(proposal_id)"),
        "shadow": ("Propor sombras", "graph.tune_omni_antennas()"),
        "apply_shadow": ("Aplicar sombras", "graph.apply_omni_antennas(proposal_id)"),
        "export": ("Consultar plano", "project.preview_placements()"),
        "close": ("Encerrar", "project.close()"),
    }

    def __init__(self, project, *, endpoint_labels=("Extremo A", "Extremo B")):
        self.project = project
        self.endpoint_labels = endpoint_labels
        self.busy = self.closed = False
        self.proposals = {}
        self.status = w.HTML("Consulte os ganhos iniciais ou compare as camadas já salvas.")
        self.progress = w.HTML()
        self.summary = w.HTML()
        self.views = {key: w.HTML("Nenhum resultado nesta sessão.") for key in
                      ("reference", "point", "shadow", "compare", "export")}
        self.tabs = w.Tab(children=list(self.views.values()))
        for i, title in enumerate(("Referência", "Direcionais", "Omnis", "Comparação", "Plano")):
            self.tabs.set_title(i, title)
        self.buttons = {}
        for key, (label, _) in self.steps.items():
            button = w.Button(description=label, layout=w.Layout(width="auto"))
            button.on_click(lambda _, action=key: self._click(action))
            self.buttons[key] = button

        def row(title, *keys):
            label = w.HTML(f"<b>{title}</b>", layout=w.Layout(width="165px"))
            return w.Box([label, *(self.buttons[k] for k in keys)],
                         layout=w.Layout(flex_flow="row wrap", align_items="center"))

        help_text = "<p>Se necessário, o painel cria os enlaces com graph.build_candidate_edges().</p>"
        help_text += "".join(f"<p>{label} · <code>{escape(command)}</code></p>"
                             for label, command in self.steps.values())
        help_panel = w.Accordion(children=[w.HTML(help_text)], selected_index=None)
        help_panel.set_title(0, "Operações do SDK e argumentos")
        self.widget = w.VBox([
            w.HTML("<b>Orientação de antenas</b> · " + escape(project.path.name)),
            row("1. Referência", "reference"),
            row("2. Direcionais", "point", "apply_point"),
            row("3. Omnidirecionais", "shadow", "apply_shadow"),
            row("4. Resultados", "compare", "export"),
            row("5. Finalização", "close"),
            self.status, self.progress, self.summary, self.tabs, help_panel])
        self._buttons()

    def _buttons(self):
        for key, button in self.buttons.items():
            blocked = key.startswith("apply_") and key[6:] not in self.proposals
            button.disabled = self.busy or self.closed or blocked
            button.button_style = "primary" if key.startswith("apply_") and not button.disabled else ""

    def _show(self, key, content):
        self.views[key].value = content
        self.tabs.selected_index = list(self.views).index(key)

    def _invalidate(self):
        for key in self.proposals:
            self.views[key].value = "Prévia desatualizada. Solicite outra proposta."
        self.proposals.clear()
        self.views["compare"].value = "Atualize a comparação com a referência."
        self.views["export"].value = "Consulte o plano atualizado."

    def _request_action(self, action, proposal_id):
        graph = self.project.graph
        if action == "close":
            return self.project.close()
        if action == "export":
            return self._checked(self.project.preview_placements())
        if action in ("reference", "compare", "point", "shadow"):
            candidates = graph.get_candidate_edges()
            if any(i.get("code") == "candidate_graph_missing" for i in candidates.get("issues", [])):
                candidates = graph.build_candidate_edges()
            self._checked(candidates)
        if action == "reference":
            return self._checked(graph.prepare_metric_inputs(placement_level=0))
        if action == "compare":
            layers = self._checked(self.project.preview_placements())["placement_layers"]
            levels = [0]
            if layers:
                levels.append(layers[0]["level"])
            if len(layers) > 1:
                levels.append(layers[-1]["level"])
            return {level: self._checked(graph.prepare_metric_inputs(placement_level=level))
                    for level in levels}
        if action == "point":
            return self._checked(graph.tune_directional_antennas(adjust_downtilt=True))
        if action == "shadow":
            return self._checked(graph.tune_omni_antennas())
        if action == "apply_point":
            return self._checked(graph.apply_directional_antennas(proposal_id))
        if action == "apply_shadow":
            return self._checked(graph.apply_omni_antennas(proposal_id))
        raise ValueError(action)

    def _present(self, action, report, stamp):
        from ..antenna import (show_antenna_placements, show_directional_proposal,
                               show_effective_gains, show_omni_proposal)
        if action == "close":
            self.closed = True
            return "Projeto encerrado. Arquivos locais preservados."
        if action == "reference":
            view = show_effective_gains(report, endpoint_labels=self.endpoint_labels)
            self._show(action, view.data)
            return "Ganhos iniciais calculados sem alterar as antenas."
        if action == "compare":
            levels = list(report)
            labels = ("Inicial", f"Nível {levels[1]}" if len(levels) > 2 else "Atual", "Atual")
            view = show_effective_gains(*report.values(), endpoint_labels=self.endpoint_labels,
                                        stage_labels=labels)
            self._show(action, view.data)
            if len(levels) == 1:
                return "Somente a configuração inicial está disponível."
            return "Níveis comparados · " + " → ".join(map(str, levels))
        if action == "export":
            self._show(action, show_antenna_placements(report).data)
            return "Plano atual consultado."
        if action in ("point", "shadow"):
            render = show_directional_proposal if action == "point" else show_omni_proposal
            self._show(action, "<b>Prévia · aguardando aplicação</b>" + render(report).data)
            self.proposals[action] = report["proposal_id"]
            return "Confira a proposta antes de aplicar."
        operation, family = action.split("_")
        previous = self.views[family].value
        self._invalidate()
        self._show(family, previous.replace("Prévia · aguardando aplicação", "Aplicada · " + stamp))
        return "Ajuste aplicado. As demais prévias precisam ser renovadas."

    async def run(self, action):
        if self.buttons[action].disabled:
            return
        self.busy = True
        self._buttons()
        label, command = self.steps[action]
        proposal = self.proposals.get(action[6:]) if action.startswith("apply_") else None
        self.status.value = f"Executando {label}…"
        try:
            with activity(self.progress, label):
                report = await asyncio.to_thread(self._request_action, action, proposal)
            stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            self.status.value = self._present(action, report, stamp)
            if proposal:
                command = command.replace("proposal_id", repr(proposal))
            self.summary.value = f"<small>{stamp} · {label} · {escape(command)}</small>"
        except Exception as exc:
            if action.startswith("apply_"):
                self._invalidate()
            self.status.value = "Verifique os resultados antes de continuar. " + escape(
                error_message(exc, "Operação não concluída. Confira o projeto e os vizinhos de rádio."))
        finally:
            self.busy = False
            self._buttons()
