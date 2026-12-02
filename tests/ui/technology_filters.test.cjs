const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../../client_sdk_v2/src/cisei_planning_sdk_v2/ui/_vis_network.html'),'utf8');
const script=html.slice(html.indexOf('function edgeTechnology('),html.indexOf('function make('));
const elements={'tech-filter':{value:'all'},'internal-links':{checked:true},layout:{value:'topology'},'filter-summary':{},'detail-title':{},details:{}};
const saved={nodes:[{node_id:'tower',tech:'lte'},{node_id:'gw-lte',tech:'lte'},
 {node_id:'gw-wisun',tech:'wisun'},{node_id:'leaf',tech:'wisun'},
 {node_id:'isolated-lte',tech:'lte'},{node_id:'isolated-wisun',tech:'wisun'}]};
const records=new Map(saved.nodes.map(n=>[n.node_id,n]));
const edgeRows=[{id:'lte',src:'tower',dst:'gw-lte',record:{kind:'rf',src_tech:'lte'}},
 {id:'wisun',src:'gw-wisun',dst:'leaf',record:{kind:'rf',attrs:{tech:'wisun'}}},
 {id:'internal',src:'gw-lte',dst:'gw-wisun',record:{kind:'internal',metric:0}}];
const source=JSON.stringify({saved,edgeRows});let nodeChanges=[],edgeChanges=[];
const ctx={saved,records,edgeRows,id:n=>n.node_id,$:id=>elements[id],
 isInternalLink:e=>e.record.kind==='internal',nodes:{update:r=>nodeChanges=r},edges:{update:r=>edgeChanges=r},
 graph:null,selected:null,page:0,renderTable(){},finite:Number.isFinite};
vm.createContext(ctx);vm.runInContext(script,ctx);
function visible(){return new Set(nodeChanges.filter(n=>!n.hidden).map(n=>n.id))}
function links(){return edgeChanges.filter(e=>!e.hidden).map(e=>e.id).sort()}
ctx.applyTechFilter();assert.equal(visible().size,6);assert.equal(links().length,3);
elements['tech-filter'].value='wisun';elements['internal-links'].checked=false;ctx.applyTechFilter();
assert.deepEqual(links(),['wisun']);assert.equal(visible().size,3);assert.ok(visible().has('isolated-wisun'));assert.ok(!visible().has('tower'));
elements['internal-links'].checked=true;ctx.applyTechFilter();
assert.deepEqual(links(),['wisun']);assert.ok(!visible().has('gw-lte'));assert.ok(!visible().has('isolated-lte'));
// Cross-technology internal connections never pull another interface into a
// technology-specific view. All technologies is the explicit context view.
elements['tech-filter'].value='all';ctx.applyTechFilter();
assert.deepEqual(links(),['internal','lte','wisun']);assert.equal(visible().size,6);
elements['tech-filter'].value='lte';elements['internal-links'].checked=false;ctx.selected={edge:'wisun'};ctx.applyTechFilter();
assert.deepEqual(links(),['lte']);assert.equal(ctx.selected,null);assert.ok(visible().has('isolated-lte'));
// An inspection/selection refresh must not restore hidden technologies.
ctx.edgeRows=[edgeRows[1],edgeRows[2]];ctx.applyTechFilter();assert.equal(links().length,0);
assert.equal(JSON.stringify({saved,edgeRows}),source);
console.log('Strict interface filters exclude cross-technology internal endpoints, preserve isolated interfaces and leave saved data unchanged.');
