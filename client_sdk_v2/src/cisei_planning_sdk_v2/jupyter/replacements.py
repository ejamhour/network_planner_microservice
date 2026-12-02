"""Readable equipment rules and device counts, without preparing or planning."""
from collections import Counter
from hashlib import sha256
from html import escape
import json
from pathlib import Path

from IPython.display import HTML
import tomlkit


def show_replacement_rules(recipe, report=None):
    """Show ordered TOML rules and optional per-rule device counts.

    recipe is a local extension.toml path. report is a preparation report dict
    or replacement_report.json path. Counts are per original CSV device/site,
    not per radio interface. Saved reports must match the displayed recipe hash.
    This reads local files only; it never applies rules or calls a service.
    """
    raw = Path(recipe).read_bytes()
    document = tomlkit.parse(raw.decode('utf-8')).unwrap()
    rules = document.get('replacement', {}).get('rules', [])
    if not isinstance(rules, list) or not rules:
        raise ValueError('Recipe has no ordered replacement rules.')
    counts = None
    if report is not None:
        if isinstance(report, (str, Path)):
            report = json.loads(Path(report).read_text(encoding='utf-8'))
        if (report.get('format') != 'cisei-replacement-report' or report.get('version') != 1
                or report.get('recipe_sha256') != sha256(raw).hexdigest()):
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
        if 'rank_lte' in rule:
            terms.append(f"saved source rank ≤ {rule['rank_lte']}")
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
    definitions = tomlkit.dumps({'replacement': {'rules': rules}})
    text += '<h4>Rule definitions from extension.toml</h4><pre>' + escape(definitions) + '</pre>'
    return HTML(text)
