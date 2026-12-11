// Pure presentation layout over saved calculated interface ranks. No RF logic.
function rankPositions(network) {
 const planned=new Map(network.planned.map(n=>[String(n.node_id),n]));
 const rankOf=n=>{
  const value=planned.get(String(n.node_id))?.rank;
  // Inventory initial ranks are not substituted for missing calculated evidence.
  return typeof value==='number'&&Number.isFinite(value)&&value>=0?value:null;
 };
 const rows=network.nodes.map(n=>({id:String(n.node_id),rank:rankOf(n),
  parent:planned.get(String(n.node_id))?.parent,label:String(n.node_id)}));
 const maximum=Math.max(0,...rows.filter(n=>n.rank!==null).map(n=>n.rank));
 const positions=new Map(),placed=[];
 // Keep a stable ordering by parent within each rank, then by interface ID.
 rows.sort((a,b)=>(a.rank??Infinity)-(b.rank??Infinity)||
  String(a.parent??'').localeCompare(String(b.parent??''))||a.id.localeCompare(b.id));
 const roots=rows.filter(n=>n.rank===0),rootX=new Map(roots.map((n,i)=>[n.id,(i-(roots.length-1)/2)*360]));
 for(const row of rows){
  const y=(row.rank===null?maximum+2:row.rank)*180;
  const parent=positions.get(String(row.parent));
  const desired=rootX.get(row.id)??parent?.x??0;
  const halfWidth=Math.max(90,row.label.length*4+24);
  // Nearby ranks can be less than one hop apart: reserve label footprints
  // across adjacent levels, not only for nodes with exactly equal ranks.
  const blockers=placed.filter(n=>Math.abs(n.y-y)<100);
  const candidates=[desired];
  for(const n of blockers){candidates.push(n.x-n.halfWidth-halfWidth-30,n.x+n.halfWidth+halfWidth+30)}
  candidates.sort((a,b)=>Math.abs(a-desired)-Math.abs(b-desired)||a-b);
  const x=candidates.find(x=>blockers.every(n=>Math.abs(n.x-x)>=n.halfWidth+halfWidth+29));
  const point={id:row.id,x:x??desired,y,halfWidth};
  positions.set(row.id,point);placed.push(point);
 }
 return rows.map(n=>{const p=positions.get(n.id);return {id:n.id,x:p.x,y:p.y}});
}
