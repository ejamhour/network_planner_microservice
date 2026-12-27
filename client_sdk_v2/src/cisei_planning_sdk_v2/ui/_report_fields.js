function reportFieldLabel(name) {
    const words = name.replaceAll('_', ' ');
    return words.charAt(0).toUpperCase() + words.slice(1);
}

function reportValue(value) {
    if (value === null || value === undefined) return 'Unavailable';
    if (typeof value === 'boolean') return value ? 'Yes' : 'No';
    if (typeof value !== 'object') return String(value);
    const entries = Object.entries(value);
    if (entries.length === 0) return 'None';
    const list = document.createElement(Array.isArray(value) ? 'ol' : 'dl');
    for (const [key, item] of entries) {
        if (!Array.isArray(value)) {
            const label = document.createElement('dt');
            label.textContent = reportFieldLabel(key);
            list.append(label);
        }
        const field = document.createElement(Array.isArray(value) ? 'li' : 'dd');
        field.append(reportValue(item));
        list.append(field);
    }
    return list;
}

// Present installation overrides using the source profile; raw records retain IDs.
function antennaDisplayFields(network, node) {
 const profiles=network.antennas||{};
 const placement=network.placements?.placements?.[node.node_id]||{};
 const effective=profiles[node.antenna_id]||{};
 let profile=placement.antenna_id||effective.placement_base_antenna_id||node.antenna_id;
 const visited=new Set();
 while(profile&&profiles[profile]?.placement_base_antenna_id&&!visited.has(profile)){
  visited.add(profile);profile=profiles[profile].placement_base_antenna_id;
 }
 const settings={...effective,...placement};
 if(settings.shadow_opposite && placement.shadow_azimuth_deg==null){
  settings.shadow_azimuth_deg=node.effective_shadow_azimuth_deg;
 }
 const fields={'Antenna profile':typeof profile==='string'&&profile.startsWith('__placement_')?'Customized antenna (source profile unavailable)':profile};
 for(const [key,label]of [['azimuth_deg','Azimuth (°)'],['downtilt_deg','Downtilt (°)'],['beamwidth_deg','Beamwidth (°)'],['shadow_opposite','Shadow opposite boresight'],['shadow_azimuth_deg','Shadow azimuth (°)'],['shadow_width_deg','Shadow width (°)'],['shadow_loss_db','Shadow loss (dB)']]){
  if(settings[key]!=null)fields[label]=settings[key];
 }
 return fields;
}
