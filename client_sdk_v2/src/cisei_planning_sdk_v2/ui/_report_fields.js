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
