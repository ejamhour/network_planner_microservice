"""Show actual rules and device counts instead of raw preparation JSON."""
from hashlib import sha256
import json
from pathlib import Path

import pytest

from cisei_planning_sdk_v2.jupyter import show_replacement_rules


@pytest.fixture
def recipe(tmp_path):
    path=tmp_path/'extension.toml'
    path.write_text('''[[replacement.rules]]
name = "Upgrade <good>"
profile = "lte_leaf"
rank_lte = 2.0
replace_with = "dual_radio"

[[replacement.rules]]
name = "Fallback"
profile = "lte_leaf"
tags = { area = "<north>" }
replace_with = "wisun_only"
''')
    return path


def report_for(recipe):
    return {'format':'cisei-replacement-report','version':1,
            'recipe_sha256':sha256(recipe.read_bytes()).hexdigest(),
            'replacements':[{'site_id':'dual','rule_index':0},
                            {'site_id':'other','rule_index':1},
                            {'site_id':'tower','rule_index':None}]}


def test_rules_visible_before_preparation_and_counts_are_per_device(recipe):
    html=show_replacement_rules(recipe).data
    assert 'saved source rank ≤ 2.0' in html
    assert 'Not applied' in html and '[[replacement.rules]]' in html
    assert 'rank_lte = 2.0' in html and 'replace_with = &quot;dual_radio&quot;' in html
    assert '&lt;good&gt;' in html and '<good>' not in html
    assert 'area = &lt;north&gt;' in html
    html=show_replacement_rules(recipe,report_for(recipe)).data
    assert 'Not applied' not in html
    assert 'Total devices: 3. Matched by rules: 2.' in html
    assert 'Unchanged devices' in html and 'A dual-radio device counts once.' in html
    saved=recipe.parent/'replacement_report.json';saved.write_text(json.dumps(report_for(recipe)))
    assert show_replacement_rules(recipe,saved).data==html


def test_stale_recipe_and_duplicate_devices_are_rejected(recipe):
    report=report_for(recipe)
    recipe.write_text(recipe.read_text().replace('2.0','3.0'))
    with pytest.raises(ValueError,match='does not match'):show_replacement_rules(recipe,report)
    report=report_for(recipe);report['replacements'].append(report['replacements'][0])
    with pytest.raises(ValueError,match='duplicate'):show_replacement_rules(recipe,report)


@pytest.mark.parametrize('saved_crlf', [False, True])
def test_recipe_report_allows_only_line_ending_changes(recipe,saved_crlf):
    lf=recipe.read_bytes().replace(b'\r\n',b'\n')
    recipe.write_bytes(lf.replace(b'\n',b'\r\n') if saved_crlf else lf)
    report=report_for(recipe)
    recipe.write_bytes(lf if saved_crlf else lf.replace(b'\n',b'\r\n'))
    assert 'Total devices: 3.' in show_replacement_rules(recipe,report).data
    recipe.write_bytes(recipe.read_bytes().replace(b'2.0',b'3.0'))
    with pytest.raises(ValueError,match='does not match'):
        show_replacement_rules(recipe,report)


def test_missing_report_shows_rules_without_stale_counts(recipe):
    html=show_replacement_rules(recipe,recipe.parent/'missing.json').data
    assert 'Replacement report is missing' in html and 'Not applied' in html
    assert 'Total devices:' not in html


def test_hybrid_notebook_previews_sql_before_preparation():
    root=Path(__file__).resolve().parents[1]
    notebook=json.loads((root/'examples_v2/notebooks/v2_example_3_lte_hybrid.ipynb').read_text())
    code=[''.join(c['source']) for c in notebook['cells'] if c['cell_type']=='code']
    preview=next(i for i,s in enumerate(code) if s.startswith('replacement_preview = preview_replacements('))
    prepare=next(i for i,s in enumerate(code) if s.startswith('replacement_report = prepare_derived_project('))
    assert preview<prepare
    assert 'extension_sql.toml' in code[preview] and 'extension_sql.toml' in code[prepare]
    assert any('show_replacement_preview(replacement_report["selection_preview"])' in s for s in code[prepare+1:])
    assert not any('show_replacement_rules(' in s for s in code)
    assert not any('try:' in s or 'def ' in s for s in code)
    for source in code:
        compile(source, '<notebook cell>', 'exec')
