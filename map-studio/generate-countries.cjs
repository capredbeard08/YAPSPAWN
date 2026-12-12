const fs = require('node:fs');
const path = require('node:path');
const source = require('world-countries');
const out = {};
for (const country of source) {
  if (!country.geometry || !country.name) continue;
  const geometry = country.geometry;
  const polygons = geometry.type === 'Polygon' ? [geometry.coordinates] : geometry.type === 'MultiPolygon' ? geometry.coordinates : [];
  const rings = polygons.flatMap(polygon => polygon.map(ring => ring.map(([lon, lat]) => [lon, lat])));
  if (!rings.length) continue;
  out[country.name.common] = rings;
  if (country.name.official) out[country.name.official] = rings;
}
const target = path.join(__dirname, 'assets', 'countries.js');
fs.mkdirSync(path.dirname(target), {recursive:true});
fs.writeFileSync(target, 'window.COUNTRIES = ' + JSON.stringify(out) + ';\n');
console.log('Generated country polygons:', Object.keys(out).length);
