// The map archive contains Web Mercator coordinates, in pixels at zoom 19.
// Draw in Leaflet's tile pane so markers, hit testing and distance calculations
// use exactly the same projection in the game and the catalog.
(() => {
    if (!window.L) return;
    const coverage = L.latLngBounds([55.865, 92.56], [56.165, 93.25]);
    const size = 512;
    const cache = new Map();

    function block(key) {
        if (!cache.has(key)) {
            const loading = fetch('/map/' + key).then(async response => {
                if (!response.ok) throw new Error('Карта недоступна');
                const layers = await response.json();
                for (const rows of Object.values(layers)) {
                    for (const row of rows) {
                        let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
                        const coords = row[0];
                        for (let i = 0; i < coords.length;) {
                            if (coords[i] === null) { i++; continue; }
                            const x = coords[i++], y = coords[i++];
                            left = Math.min(left, x); right = Math.max(right, x);
                            top = Math.min(top, y); bottom = Math.max(bottom, y);
                        }
                        row.bounds = [left, top, right, bottom];
                    }
                }
                return layers;
            }).catch(error => {
                cache.delete(key);
                throw error;
            });
            if (cache.size >= 32) cache.delete(cache.keys().next().value);
            cache.set(key, loading);
        }
        return cache.get(key);
    }

    function draw(ctx, layers, z, offsetX, offsetY) {
        const scale = 2 ** (z - 19);
        const labels = [];
        const onScreen = ({bounds: [x, y, r, b]}) =>
            x * scale < offsetX + size + 32 && r * scale > offsetX - 32 &&
            y * scale < offsetY + size + 32 && b * scale > offsetY - 32;

        function trace(path, points) {
            let start = true;
            for (let i = 0; i < points.length;) {
                if (points[i] === null) { start = true; i++; continue; }
                const x = points[i++] * scale - offsetX, y = points[i++] * scale - offsetY;
                if (start) path.moveTo(x, y);
                else path.lineTo(x, y);
                start = false;
            }
        }

        function caption(row, name, priority, fontSize, color) {
            if (!name || name.length > 58) return;
            const [x, y, r, b] = row.bounds;
            labels.push({name, priority, fontSize, color, angle: 0,
                x: (x+r) * scale / 2 - offsetX, y: (y+b) * scale / 2 - offsetY});
        }

        ctx.fillStyle = '#f6f4ec';
        ctx.fillRect(0, 0, size, size);
        ctx.lineCap = ctx.lineJoin = 'round';
        const fills = {
            residential:'#ece9e3', industrial:'#e6e2eb', campus:'#fff0cd',
            wood:'#badcb8', park:'#cee8b9', pitch:'#a9d8bd', water:'#93ccea',
            building:'#d5c9be'
        };
        for (const [type, color] of Object.entries(fills)) {
            ctx.fillStyle = color;
            for (const row of layers[type] || []) {
                if (!onScreen(row)) continue;
                const shape = new Path2D();
                trace(shape, row[0]);
                ctx.fill(shape, 'evenodd');
                if (type === 'building' && z >= 16) {
                    ctx.strokeStyle = '#b7a99d';
                    ctx.lineWidth = 0.75;
                    ctx.stroke(shape);
                    if (z >= 17) caption(row, row[2], 8, 11, '#635750');
                }
                if (!row[1]) continue;
                if ((type === 'campus' && z >= 14) || (type === 'building' && z >= 16))
                    caption(row, row[1].replace(/Сибирский федеральный университет/gi, 'СФУ'), 4, 12, '#5b4658');
                if (type === 'park' && z >= 14) caption(row, row[1], 5, 12, '#336745');
                if (type === 'water' && z >= 12) caption(row, row[1], 5, 13, '#18648c');
            }
        }

        const widths = {stream:2, rail:1.6, path:1.4, drive:3, street:5, secondary:7, primary:8, trunk:9};
        const colors = {stream:'#86c8eb', rail:'#998e9b', path:'#b58e78', drive:'#fff',
            street:'#fff', secondary:'#fff9da', primary:'#ffda86', trunk:'#f9b273'};
        const strokes = [];
        for (const [kind, base] of Object.entries(widths)) {
            if (z < 12 && kind === 'street' || z < 15 && kind === 'path') continue;
            const path = new Path2D();
            for (const row of layers[kind] || []) {
                if (!onScreen(row)) continue;
                trace(path, row[0]);
                if (!row[1] || !['street','secondary','primary','trunk'].includes(kind)) continue;
                if (z < (kind === 'street' ? 15 : 12)) continue;
                const name = row[1].replace(/улица /gi, 'ул. ').replace(/проспект /gi, 'пр. ');
                const points = row[0];
                // Pick the longest visible span of the street as the label baseline.
                let best = null, length = 0;
                for (let i = 2; i < points.length; i += 2) {
                    const x = points[i-2] * scale - offsetX, y = points[i-1] * scale - offsetY;
                    const dx = (points[i] - points[i-2]) * scale, dy = (points[i+1] - points[i-1]) * scale;
                    const cx = x + dx / 2, cy = y + dy / 2;
                    const span = Math.hypot(dx, dy);
                    if (span <= length || cx < 0 || cx > size || cy < 0 || cy > size) continue;
                    length = span;
                    best = {x:cx, y:cy, angle:Math.atan(dy / (dx || 0.0001))};
                }
                if (best && length > 14) labels.push({...best, name, priority:kind === 'street' ? 6 : 3,
                    fontSize:z >= 16 ? 12 : 11, color:'#514f50'});
            }
            const linear = ['rail','path','stream'].includes(kind);
            const width = linear ? base : Math.max(0.9, base * Math.min(4, 2 ** ((z - 15) / 2)));
            if (!linear && z >= 13) {
                ctx.strokeStyle = kind === 'primary' || kind === 'trunk' ? '#dfa453' : '#cec9be';
                ctx.lineWidth = width + 1.5;
                ctx.stroke(path);
            }
            strokes.push({path, kind, width});
        }
        for (const {path, kind, width} of strokes) {
            ctx.strokeStyle = colors[kind];
            ctx.lineWidth = width;
            ctx.setLineDash(kind === 'rail' ? [6, 3] : kind === 'path' ? [3, 3] : []);
            ctx.stroke(path);
        }
        ctx.setLineDash([]);
        for (const row of layers.district || []) {
            if (row[1] === 'Красноярск' && z > 12) continue;
            caption(row, row[1], 1, z < 13 ? 15 : 16, '#37445a');
        }
        if (z >= 12) for (const row of layers.locality || []) caption(row, row[1], 2, 13, '#49536a');
        if (z >= 15) for (const row of layers.poi || []) caption(row, row[1], 5, 12, '#755380');
        if (z >= 17) for (const row of layers.stop || []) caption(row, row[1], 7, 11, '#12628f');
        drawLabels(ctx, labels);
    }

    function drawLabels(ctx, labels) {
        const occupied = [], used = new Set();
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.lineWidth = 3;
        ctx.strokeStyle = 'rgba(255,255,255,.92)';
        for (const item of labels.sort((a,b) => a.priority - b.priority)) {
            const {name, x, y, angle, priority, fontSize, color} = item;
            if (x < 0 || x >= size || y < 0 || y >= size || (priority < 8 && used.has(name))) continue;
            ctx.font = (priority <= 2 ? 'bold ' : '') + fontSize + 'px Arial, sans-serif';
            const width = ctx.measureText(name).width / 2 + 4;
            const a = Math.abs(Math.cos(angle)), b = Math.abs(Math.sin(angle));
            const dx = width * a + 10 * b, dy = width * b + 10 * a;
            if (x-dx < 0 || x+dx >= size || y-dy < 0 || y+dy >= size) continue;
            if (occupied.some(r => x+dx > r[0] && x-dx < r[2] && y+dy > r[1] && y-dy < r[3])) continue;
            occupied.push([x-dx,y-dy,x+dx,y+dy]);
            used.add(name);
            ctx.save();
            ctx.translate(x,y);
            ctx.rotate(angle);
            ctx.strokeText(name,0,0);
            ctx.fillStyle = color;
            ctx.fillText(name,0,0);
            ctx.restore();
        }
    }

    const CityLayer = L.GridLayer.extend({
        createTile(coords, done) {
            const canvas = L.DomUtil.create('canvas');
            const ratio = Math.min(2, window.devicePixelRatio || 1);
            canvas.width = canvas.height = size * ratio;
            const ctx = canvas.getContext('2d');
            ctx.scale(ratio, ratio);
            const level = coords.z < 14 ? 10 : 13;
            const span = 2 ** (coords.z - 1 - level);
            const x = Math.floor(coords.x / span), y = Math.floor(coords.y / span);
            const key = [level, x, y].join('/');
            block(key).then(data => {
                draw(ctx, data, coords.z, (coords.x % span) * size, (coords.y % span) * size);
                canvas.dataset.block = key;
                done(null, canvas);
            }).catch(error => done(error, canvas));
            return canvas;
        }
    });

    window.offlineMap = id => {
        const map = L.map(id, {maxZoom:19, minZoom:11, maxBounds:coverage, maxBoundsViscosity:1});
        const limit = () => map.setMinZoom(Math.max(11, Math.min(19, map.getBoundsZoom(coverage, true))));
        limit();
        map.on('resize', limit);
        L.control.scale({imperial:false}).addTo(map);
        const tiles = new CityLayer({
            tileSize:size, bounds:coverage, noWrap:true, keepBuffer:1,
            attribution:'<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© участники OpenStreetMap</a> · ODbL'
        });
        return {map, tiles};
    };
})();
