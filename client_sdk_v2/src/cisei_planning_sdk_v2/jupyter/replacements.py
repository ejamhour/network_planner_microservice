"""Readable equipment rules and device counts, without preparing or planning."""
from collections import Counter
from hashlib import sha256
from html import escape
import json
from pathlib import Path

from IPython.display import HTML
import tomlkit


def show_replacement_preview(report):
    """Display selected original equipment and proposed actions without applying."""
    if report.get('format') != 'cisei-network-selection-preview':
        raise ValueError('Use the report returned by preview_replacements().')
    parts = ['<h3>Replacement selection preview</h3>',
             '<p>Original equipment selected by each rule. This display makes no project changes.</p>']
    for name, view in report.get('views', {}).items():
        parts.append('<details><summary>View: ' + escape(str(name)) + '</summary><pre>'
                     + escape(view['select']) + '</pre></details>')
    for name, group in report['groups'].items():
        parts.append('<details><summary>' + escape(str(name)) + f" — {len(group['device_ids'])} devices</summary>")
        parts.append('<pre>' + escape(group['select']) + '</pre>')
        parts.append('<table><thead><tr><th>device_id</th><th>site_id</th><th>device_profile</th></tr></thead><tbody>')
        for device in group['devices']:
            parts.append('<tr>' + ''.join('<td>' + escape(str(device.get(key, ''))) + '</td>'
                                         for key in ('device_id', 'site_id', 'device_profile')) + '</tr>')
        parts.append('</tbody></table></details>')
    parts.append('<h4>Ordered replacement actions</h4><table><thead><tr><th>Order</th><th>Source set or device</th><th>Replacement profile</th><th>Devices to change</th></tr></thead><tbody>')
    for action in report['diagnostics']:
        if action['stage'] == 'replacement':
            parts.append('<tr>' + ''.join('<td>' + escape(str(value)) + '</td>' for value in (
                action['index'] + 1, action.get('from_set', action.get('device_id')), action['replace_with'], len(action['selected_ids']))) + '</tr>')
    parts.append('</tbody></table>')
    for action in report.get('assignments', []):
        if 'interface_ids' in action:
            parts.append('<h4>' + escape(action['id']) + ' · ' + escape(action['replace_with']) + '</h4>')
            for alias, iid in action['interface_ids'].items():
                peers = action.get('link_assignment', {}).get(alias, [])
                parts.append('<p>' + escape(f"{alias} → {iid} · {', '.join(peers)}") + '</p>')
            for link in action['internal_links']:
                parts.append('<p>Internal · ' + escape(f"{link['src']} ↔ {link['dst']}") + '</p>')
    return HTML(''.join(parts))


def show_replacement_rules(recipe, report=None):
    """Show ordered TOML rules and optional per-rule device counts.

    recipe is a local extension.toml path. report is a preparation report dict
    or replacement_report.json path. Counts are per original CSV device/site,
    not per radio interface. Saved reports must match the displayed recipe hash,
    allowing only LF/CRLF checkout differences.
    This reads local files only; it never applies rules or calls a service.
    """
    raw = Path(recipe).read_bytes()
    document = tomlkit.parse(raw.decode('utf-8')).unwrap()
    rules = document.get('replacement', {}).get('rules', [])
    if not isinstance(rules, list) or not rules:
        raise ValueError('Recipe has no ordered replacement rules.')
    counts = None
    report_missing = False
    if isinstance(report, (str, Path)):
        path = Path(report)
        if path.is_file():
            report = json.loads(path.read_text(encoding='utf-8'))
        else:
            report = None
            report_missing = True
    if report is not None:
        lf = raw.replace(b'\r\n', b'\n')
        recipe_hashes = {sha256(data).hexdigest() for data in (raw, lf, lf.replace(b'\n', b'\r\n'))}
        if (report.get('format') != 'cisei-replacement-report' or report.get('version') != 1
                or report.get('recipe_sha256') not in recipe_hashes):
            raise ValueError('Replacement report does not match this recipe. Show the recipe used for preparation.')
        counts = Counter()
        seen = set()
        for row in report['replacements']:
            site = row['site_id']
            index = row['rule_index']
            if site in seen or index is not None and (type(index) is not int or not 0 <= index < len(rules)):
                raise ValueError('Replacement report contains duplicate devices or an invalid rule index.')
            seen.add(site)
            counts[index] += 1
    rows = []
    for index, rule in enumerate(rules):
        terms = [f"profile = {rule['profile']}"]
        for bound, symbol in [('rank_lt','<'),('rank_lte','≤'),('rank_gt','>'),('rank_gte','≥')]:
            if bound in rule:
                terms.append(f"saved source rank {symbol} {rule[bound]}")
        if 'rank_unreachable' in rule:
            terms.append('source LTE unreachable' if rule['rank_unreachable'] else 'source LTE reachable')
        if 'nearest' in rule:
            nearest = rule['nearest']
            terms.append(f"nearest {nearest['count']} per {nearest['target_profile']} within {nearest['limit_m']} m")
        for key, value in rule.get('tags', {}).items():
            terms.append(f'{key} = {value}')
        count = str(counts[index]) if counts is not None else 'Not applied'
        rows.append('<tr>' + ''.join(f'<td>{escape(str(value))}</td>' for value in (
            index + 1, rule.get('name', ''), ' AND '.join(terms), rule['replace_with'], count)) + '</tr>')
    text = ('<h3>Equipment replacement rules</h3>'
            '<p>Ordered, first match wins against original devices; replacements do not cascade. '
            'The fallback rule applies only to devices not matched earlier. '
            'A dual-radio device counts once.</p>'
            '<table><thead><tr><th>Order</th><th>Rule</th><th>Condition</th>'
            '<th>New profile</th><th>Devices affected</th></tr></thead><tbody>' + ''.join(rows))
    if counts is not None:
        text += f'<tr><td colspan="4">Unchanged devices (no matching rule)</td><td>{counts[None]}</td></tr>'
    text += '</tbody></table>'
    if counts is not None:
        text += f'<p>Total devices: {sum(counts.values())}. Matched by rules: {sum(counts.values())-counts[None]}.</p>'
        for selection in report.get('gateway_selection', []):
            uncovered = sum(row['available']==0 for row in selection['shortages'])
            text += '<p>' + escape(f"Gateway selection: {selection['selected_gateways']} of {selection['eligible_gateways']} eligible sites selected for {selection['target_count']} leaves. {len(selection['shortages'])} leaves have fewer than {selection['count']} candidates; {uncovered} have none.") + '</p>'
    if report_missing:
        text += '<p>Replacement report is missing. Rules are shown without counts; rerun the preparation cell to regenerate the report.</p>'
    definitions = tomlkit.dumps({'replacement': {'rules': rules}})
    text += '<h4>Rule definitions from extension.toml</h4><pre>' + escape(definitions) + '</pre>'
    return HTML(text)
