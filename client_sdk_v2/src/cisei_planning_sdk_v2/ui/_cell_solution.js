// Read-only inspection of a saved solution. Never changes its parent records.
function cellParentOptions(network, nodeId) {
 const row=network.planned.find(n=>String(n.node_id)===String(nodeId));
 if(!row)return [];
 return [...new Set([row.parent,...(row.alternate_parents||[])].filter(p=>p!=null).map(String))];
}
function cellSolutionState(network, priority, overrides, threshold) {
 if(!Number.isInteger(priority)||priority<0)throw new Error('Parent priority must be nonnegative.');
 if(typeof threshold!=='number'||!Number.isFinite(threshold)||threshold<0)throw new Error('Edge threshold must be finite and nonnegative.');
 const pair=(a,b)=>JSON.stringify([String(a),String(b)].sort());
 const known=new Map();
 for(const edge of [...(network.metrics||[]),...network.edges])known.set(pair(edge.src,edge.dst),edge);
 const sources=new Map(network.nodes.map(n=>[String(n.node_id),n]));
 const planned=new Map(network.planned.map(n=>[String(n.node_id),n]));
 const parents=new Map(),rows=[],edges=new Map();let fallback=0;
 for(const [id,node]of sources){
  const saved=planned.get(id)||{};const options=cellParentOptions(network,id);
  let selected=null;
  if(!node.connected&&options.length){
   selected=options.includes(overrides[id])?overrides[id]:(options[priority]??options[0]);
   if(!overrides[id]&&priority>=options.length)fallback++;
  }
  parents.set(id,selected);
  let metric=null;
  if(selected!=null){
   const original=known.get(pair(id,selected));
   if(original&&typeof original.metric==='number'&&Number.isFinite(original.metric))metric=original.metric;
   edges.set(pair(id,selected),{...(original||{}),src:id,dst:selected,metric});
  }
  rows.push({node_id:id,site_id:node.site_id,backbone:!!node.connected,
   preferred_parent:saved.parent??null,parent:selected,rank:saved.rank??null,
   metric,quality:selected==null?'No parent':metric==null?'Metric unavailable':metric<=threshold?'Within threshold':'Above threshold'});
 }
 function reachesAccess(id){
  const seen=new Set();
  while(sources.has(id)&&!seen.has(id)){
   if(sources.get(id).connected)return true;
   seen.add(id);id=parents.get(id);if(id==null)return false;
  }
  return false;
 }
 const targets=rows.filter(r=>!r.backbone);
 for(const row of rows)row.served=reachesAccess(row.node_id);
 const links=[...edges.values()];
 return {rows,edges:links,parents,fallback,threshold,summary:{
  within:links.filter(e=>e.metric!=null&&e.metric<=threshold).length,
  above:links.filter(e=>e.metric!=null&&e.metric>threshold).length,
  unknown:links.filter(e=>e.metric==null).length,
  unserved:targets.filter(r=>!r.served).length,targets:targets.length,
 }};
}
