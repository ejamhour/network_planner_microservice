"""Offline baseline views; charts and readable link details, no raw JSON panels."""
import html
import json
from uuid import uuid4


def training_view(report):
    rows = []
    for stage in report["stages"]:
        bars = []
        maximum = max([abs(v) for v in stage["coefficients"].values()] or [1]) or 1
        for key, value in stage["coefficients"].items():
            bars.append(f'<div>{html.escape(key)}: {value:.4f}</div>'
                        f'<div style="height:9px;background:#276992;width:{abs(value)/maximum*90:.1f}%"></div>')
        rows.append(f'<section style="margin:18px 0"><h3>{html.escape(stage["name"])}</h3>'
                    f'<p>{stage["training"]["n_training_records"]} medições no ajuste</p>{"".join(bars)}</section>')
    cache_info = (f'{report["feature_entries"]} entradas de features; '
                  if "feature_entries" in report else "")
    return (f'<div style="font:15px Arial;color:#172b39;max-width:900px">'
            f'<h2>Ajuste do modelo da tecnologia</h2><p>{cache_info}{report["input_records"]} medições; '
            f'{report["selected_records"]} selecionadas. Coeficientes das expressões do modelo.</p>'
            + ''.join(rows) + '</div>')


def evaluation_view(report):
    quantity = report.get('quantity', {'target': 'measures.rssi', 'unit': 'dBm'})
    label = quantity['target'].removeprefix('measures.')
    label = 'RSSI' if label == 'rssi' else label
    uid = 'baseline_' + uuid4().hex
    data = json.dumps(report, ensure_ascii=False, allow_nan=False).replace('<', '\\u003c')
    return f'''<div id="{uid}" style="font:15px Arial;color:#172b39;max-width:1100px">
<h2>{html.escape(label)} previsto e medido</h2><p>Selecione um ponto para inspecionar o enlace.
O limiar é uma escolha do engenheiro; os quatro grupos orientam a intervenção.</p>
<div class="summary"></div><div style="display:flex;gap:20px;flex-wrap:wrap">
<svg viewBox="0 0 650 540" style="width:650px;max-width:100%" role="img" aria-label="Comparação de {html.escape(label)} previsto e medido"></svg>
<aside style="width:300px;overflow-wrap:anywhere"><p>Selecione um enlace.</p></aside></div></div>
<script>(()=>{{
const root=document.getElementById('{uid}'),d={data};
const threshold=d.threshold??d.threshold_dbm,unit=d.quantity?.unit??'dBm',delta=unit==='dBm'?'dB':unit;
const label=d.quantity?.target.replace(/^measures[.]/,'')??'RSSI';
const names={{investigate:'Investigar instalação ou defeito',satisfactory:'Atendimento satisfatório',
measured_satisfactory:'Medição satisfatória; sem correção',review_design:'Revisar projeto'}};
const colors={{investigate:'#c14236',satisfactory:'#247753',measured_satisfactory:'#467db1',review_design:'#a96112'}};
const summary=root.querySelector('.summary');
const missing=Object.values(d.installed?.links??{{}}).filter(l=>Number.isFinite(l.prediction_only))
 .map(l=>({{tx:l.src,rx:l.dst,predicted:l.prediction_only,category:l.category}}));
names.predicted_satisfactory='Previsão satisfatória';
colors.predicted_satisfactory=colors.satisfactory;
const counts={{...d.categories}};
for(const l of missing)counts[l.category]=(counts[l.category]??0)+1;
Object.entries(counts).forEach(([k,v])=>{{const p=document.createElement('p');p.style.color=colors[k];p.textContent=names[k]+': '+v;summary.append(p);}});
const p=document.createElement('p');
p.textContent=(d.links.length?'Erro absoluto médio: '+Number(d.summary.mae).toFixed(2)+' '+delta+' · ':'')+'Limiar: '+threshold+' '+unit;
summary.append(p);
if(missing.length){{
 const legend=document.createElement('p');
 legend.textContent='● Com medição ('+d.links.length+') · ▲ Apenas previsão ('+missing.length+'). O erro médio considera apenas os enlaces medidos.';
 summary.append(legend);
}}
const svg=root.querySelector('svg'),ns='http://www.w3.org/2000/svg';
function add(tag,a,text){{let e=document.createElementNS(ns,tag);Object.entries(a).forEach(([k,v])=>e.setAttribute(k,v));if(text!==undefined)e.textContent=text;svg.append(e);return e;}}
const vals=d.links.flatMap(l=>[l.predicted,l.measured]).concat([threshold],missing.map(l=>l.predicted));
const lo=Math.floor(Math.min(...vals)/10)*10-5,hi=Math.ceil(Math.max(...vals)/10)*10+5;
const x=v=>65+(v-lo)/(hi-lo)*545,y=v=>470-(v-lo)/(hi-lo)*425;
for(let v=Math.ceil(lo/10)*10;v<=hi;v+=10){{add('line',{{x1:x(v),y1:45,x2:x(v),y2:470,stroke:'#e0e4e7'}});add('line',{{x1:65,y1:y(v),x2:610,y2:y(v),stroke:'#e0e4e7'}});add('text',{{x:x(v),y:490,'text-anchor':'middle','font-size':12}},v);add('text',{{x:55,y:y(v)+4,'text-anchor':'end','font-size':12}},v);}}
add('line',{{x1:x(lo),y1:y(lo),x2:x(hi),y2:y(hi),stroke:'#667788','stroke-dasharray':'4 4'}});
add('line',{{x1:x(threshold),x2:x(threshold),y1:45,y2:470,stroke:'#333'}});
add('line',{{x1:65,x2:610,y1:y(threshold),y2:y(threshold),stroke:'#333'}});
add('text',{{x:330,y:525,'text-anchor':'middle'}},label+' previsto '+unit);
add('text',{{x:18,y:255,transform:'rotate(-90 18 255)','text-anchor':'middle'}},label+' medido '+unit);
function detail(l){{const a=root.querySelector('aside');a.replaceChildren();function line(t,b=false){{let e=document.createElement(b?'h3':'p');e.textContent=t;a.append(e);}}
line(l.tx+' → '+l.rx,true);line(names[l.category]);line('Previsto: '+l.predicted.toFixed(2)+' '+unit);if(l.measured==null){{line('Sem medição');return;}}
line('Medido: '+l.measured.toFixed(2)+' '+unit);line('Diferença: '+l.residual.toFixed(2)+' '+delta);
line('Contribuições à previsão',true);line('Termo independente: '+l.explanation.intercept.toFixed(2)+' '+delta);
for(const group of ['fixed','learned'])Object.entries(l.explanation[group]).forEach(([k,v])=>line(k+': '+v.contribution.toFixed(2)+' '+delta));}}
if(missing.length){{
 add('rect',{{x:65,y:4,width:545,height:32,fill:'#edf2f5',rx:4}});
 add('text',{{x:58,y:17,'text-anchor':'end','font-size':11}},'Sem');
 add('text',{{x:58,y:30,'text-anchor':'end','font-size':11}},'medição');
}}
for(const l of [...d.links,...missing]){{
 const px=x(l.predicted),triangle=l.measured==null;
 const attrs={{fill:colors[l.category],tabindex:0,role:'button','aria-label':l.tx+' para '+l.rx+' · '+names[l.category]+(triangle?' · sem medição':'')}};
 const point=triangle
   ?add('polygon',{{...attrs,points:(px-4)+',24 '+px+',16 '+(px+4)+',24',stroke:'white'}})
   :add('circle',{{...attrs,cx:px,cy:y(l.measured),r:3.4,opacity:.65}});
 point.style.cursor='pointer';
 point.addEventListener('click',()=>detail(l));
 point.addEventListener('keydown',e=>{{if(e.key==='Enter'||e.key===' '){{e.preventDefault();detail(l);}}}});
}}
}})();</script>'''
