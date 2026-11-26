// Shared presentation component, inlined into both HTML renderer templates.
// Group only by the supplied device_id; never infer equipment or traffic loads.
function indexAttachedEquipment(records) {
    const index = new Map();
    for (const record of records || []) {
        const device = String(record.device_id);
        if (!index.has(device)) index.set(device, []);
        index.get(device).push(record);
    }
    return index;
}

function showAttachedEquipment(container, records, available) {
    const rows = records || [];
    make('h3', 'Attached equipment' + (rows.length ? ' (' + rows.length + ')' : ''), container);
    if (!rows.length) {
        make('p', available
            ? 'No attached equipment recorded for this device.'
            : 'Inventory was not included in this saved artifact.', container);
        return;
    }
    const required = ['equipment_id', 'equipment_type'];
    const extra = new Set(rows.flatMap(row => Object.keys(row))
        .filter(key => ![...required, 'device_id'].includes(key)));
    const columns = [...required, ...extra];
    const labels = {equipment_id: 'Equipment ID', equipment_type: 'Type', traffic_units: 'Traffic units'};
    const table = make('table', undefined, container);
    const header = make('tr', undefined, table);
    for (const name of columns) make('th', labels[name] || name, header);
    for (const record of rows) {
        const row = make('tr', undefined, table);
        for (const name of columns) make('td', fmt(record[name]), row);
    }
}
