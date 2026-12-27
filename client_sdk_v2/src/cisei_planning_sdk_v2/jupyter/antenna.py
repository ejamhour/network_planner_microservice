"""Static Jupyter views of server antenna reports. No project mutations."""
from html import escape

from IPython.display import HTML
import tomlkit

from .panels.antenna import _table


def _checked(report):
    if report.get("valid") is False:
        raise ValueError("; ".join(issue.get("message", issue.get("code", ""))
                                   for issue in report.get("issues", [])) or "Falha na operação")
    return report


def show_directional_proposal(report):
    """Show per-interface orientation and source gain toward the chosen peer."""
    changes = _checked(report)["changes"]
    rows = []
    for iid, fields in sorted(changes.items()):
        gain = report["gains"].get(iid, {})
        rows.append((iid, report["targets"][iid], fields["azimuth_deg"],
                     fields.get("downtilt_deg", "—"), gain.get("before_dbi", "—"),
                     gain.get("after_dbi", "—")))
    return HTML(f"<p>{len(rows)} interfaces direcionais</p>" + _table(
        ["Interface", "Vizinho", "Azimute °", "Tilt °", "Inicial dBi", "Proposto dBi"], rows))


def show_omni_proposal(report):
    """Show before and proposed pole shadow by source interface."""
    shadows = _checked(report)["shadows"]
    rows = [(iid, data["current"].get("shadow_azimuth_deg", "—"),
             report["changes"][iid]["shadow_azimuth_deg"],
             len(data["shadowed_before"]), len(data["shadowed_after"]),
             data["minimum_clearance_deg"]) for iid, data in sorted(shadows.items())]
    return HTML(f"<p>{len(rows)} omnis · Extremos sob sombra · "
                f"{sum(x[3] for x in rows)} → {sum(x[4] for x in rows)}</p>" + _table(
                    ["Interface", "Inicial °", "Proposta °", "Vizinhos sob sombra antes", "Vizinhos sob sombra depois", "Folga °"], rows))


def show_effective_gains(initial, directional=None, final=None, *,
                         endpoint_labels=("Extremo A", "Extremo B"),
                         stage_labels=("Inicial", "Yagis", "Final")):
    """Align server snapshots by ordered RF interface pair, excluding internal links."""
    stages = zip(stage_labels, (initial, directional, final), strict=True)
    snapshots = []
    if isinstance(endpoint_labels, str) or len(endpoint_labels) != 2:
        raise ValueError("Informe dois rótulos para os extremos.")
    headers = list(endpoint_labels)
    for label, report in stages:
        if report is None:
            continue
        if not _checked(report)["complete"]:
            raise ValueError("Use a lista completa de enlaces.")
        pairs = {}
        for row in report["records"]:
            if row.get("kind") == "internal":
                continue
            key = row["src"], row["dst"]
            if key in pairs:
                raise ValueError("Enlace duplicado.")
            pairs[key] = row["tx"]["ant_gain"], row["rx"]["ant_gain"]
        if snapshots and pairs.keys() != snapshots[0].keys():
            raise ValueError("As etapas contêm enlaces diferentes.")
        snapshots.append(pairs)
        if len(snapshots) > 1:
            headers.append(label + " (dB)")
    if len(snapshots) == 1:
        headers.extend([f"Ganho · {label} (dBi)" for label in endpoint_labels])
        headers.append("Combinado (dB)")
        rows = [(*pair, *values, sum(values)) for pair, values in sorted(snapshots[0].items())]
        title = "Ganho efetivo por extremo e soma dos dois ganhos"
    else:
        headers.insert(2, stage_labels[0] + " (dB)")
        headers.append("Variação (dB)")
        rows = []
        for pair in sorted(snapshots[0]):
            totals = [sum(stage[pair]) for stage in snapshots]
            delta = round(totals[-1] - totals[0], 3)
            rows.append((*pair, *totals, f"{delta:+.3f}" if delta else "0.000"))
        title = "Ganho combinado · Variação da última etapa em relação à inicial"
    return HTML(f"<p>{len(rows)} enlaces de rádio · {title}</p>" + _table(headers, rows))


def show_antenna_placements(report):
    """Display the installation plan returned by preview_placements."""
    placements = tomlkit.parse(_checked(report)["content"]).unwrap()["placements"]
    rows = [(iid, a.get("antenna_id", "—"), a.get("azimuth_deg", "—"),
             a.get("downtilt_deg", "—"), a.get("shadow_azimuth_deg", "—"))
            for iid, a in sorted(placements.items())]
    return HTML(f"<p>{len(rows)} interfaces · {escape(report.get('file', 'Configuração atual'))}</p>" + _table(
        ["Interface", "Perfil", "Azimute °", "Tilt °", "Sombra °"], rows))
