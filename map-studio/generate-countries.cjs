const fs = require('node:fs');
const path = require('node:path');
const countries = require('world-countries');
const topology = require('world-atlas/countries-110m.json');
const {feature} = require('topojson-client');

const geo = feature(topology, topology.objects.countries);
const byId = new Map(geo.features.map(f => [String(f.id).padStart(3, '0'), f]));
const out = {};
let count = 0;

for (const country of countries) {
  const feature = byId.get(String(country.ccn3 || '').padStart(3, '0'));
  if (!feature?.geometry || !country.name) continue;
  const geometry = feature.geometry;
  const polygons = geometry.type === 'Polygon'
    ? [geometry.coordinates]
    : geometry.type === 'MultiPolygon'
      ? geometry.coordinates
      : [];
  const rings = polygons.flatMap(polygon =>
    polygon.map(ring => ring.map(([lon, lat]) => [lon, lat]))
  );
  if (!rings.length) continue;
  out[country.name.common] = rings;
  if (country.name.official) out[country.name.official] = rings;
  count++;
}

const target = path.join(__dirname, 'assets', 'countries.js');
fs.mkdirSync(path.dirname(target), {recursive:true});
fs.writeFileSync(target, 'window.COUNTRIES = ' + JSON.stringify(out) + ';\\n');
if (count < 150) throw new Error('Country geometry incomplete: only ' + count + ' countries matched');
console.log('Generated country geometries:', count);
