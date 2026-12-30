/* The film. This is the only file you write for a new video.
   Times are seconds. Places are [lon, lat] in degrees (west and south are negative).
   camera.span = how many degrees of longitude fit across the frame (small = zoomed in). */
window.FILM = {
  size: [1080, 1920], fps: 30, duration: 31,
  // audio: 'voiceover.mp3',

  camera: [
    { t: 0,    lon: -58, lat: -6, span: 62, rot: -4 },
    { t: 8.4,  lon: -60, lat: -4, span: 50, rot: -2 },
    { t: 10.2, lon: 15,  lat: 16, span: 46, rot: 3, hold: 1.5 },   // whip east to the Sahara
    { t: 13.6, lon: 17,  lat: 17, span: 34, rot: 2 },
    { t: 15.4, lon: -20, lat: 8,  span: 104, rot: -3, hold: 1.8 }, // pull out: the whole Atlantic
    { t: 19.0, lon: -24, lat: 6,  span: 96, rot: -2 },
    { t: 20.6, lon: -58, lat: -5, span: 58, rot: -4, hold: 1.5 },  // land on the Amazon
    { t: 31,   lon: -60, lat: -4, span: 48, rot: -2 },
  ],

  layers: [
    // 1. the subject
    { type: 'country', name: 'Brazil', color: '#39d353', alpha: .35, in: 0.5, out: 8.6 },
    { type: 'zone', lon: -61, lat: -4, rx: 12, ry: 7, color: '#2f8dff', alpha: .5, in: 4.6, out: 8.6 },
    { type: 'icon', emoji: '🌳', lon: -62, lat: -4, size: 150, in: 0.8, out: 8.6 },
    { type: 'label', text: 'Amazon rainforest', lon: -60, lat: -12, size: 40, in: 1.2, out: 8.6 },
    // 2. the problem (the zone is listed first so it sits under the icons)
    { type: 'icon', emoji: '🌧️', lon: -66, lat: 5, size: 150, in: 4.8, out: 8.6, seed: 2 },
    { type: 'icon', emoji: '🌧️', lon: -54, lat: 3, size: 120, in: 5.2, out: 8.6, seed: 5 },
    { type: 'title', text: 'Poor soil', x: .5, y: .27, size: 110, glow: '#2a6bff', in: 6.2, out: 8.5 },
    // 3. the answer is far away
    { type: 'country', name: 'Chad', color: '#ffb02e', alpha: .4, in: 10.6, out: 15.6 },
    { type: 'ring', lon: 17, lat: 17, r: 4.2, in: 11.4, out: 15.2 },
    { type: 'label', text: 'Bodélé Depression', lon: 17, lat: 23.5, size: 40, in: 11.8, out: 15.2 },
    { type: 'icon', emoji: '🏜️', lon: 17, lat: 17, size: 120, in: 12.4, out: 15.2 },
    { type: 'title', text: 'The Sahara', x: .5, y: .27, size: 120, glow: '#ff8a1f', in: 12.0, out: 15.0 },
    // 4. the journey
    { type: 'zone', lon: 8, lat: 17, rx: 10, ry: 6, color: '#f2c98a', alpha: .75, seed: 4, in: 15.0, out: 26, to: { at: 15.6, dur: 3.6, lon: -28, lat: 8, rx: 42, ry: 9 } },
    { type: 'wind', from: [16, 17], dest: [-58, 0], bend: -.08, spread: 6, count: 30, width: 4, color: '#fff3dc', speed: .3, in: 15.6, out: 26 },
    { type: 'arrow', from: [0, 23], dest: [-46, 12], bend: -.1, color: '#e8eef2', in: 16.6, out: 19.6 },
    { type: 'label', text: 'Trade winds', lon: -24, lat: 26, size: 44, in: 16.9, out: 19.6 },
    // 5. the delivery
    { type: 'country', name: 'Brazil', color: '#39d353', alpha: .3, in: 21.2 },
    { type: 'counter', before: 'about', value: 27.7, decimals: 1, suffix: ' million', after: 'tons of dust a year', x: .5, y: .3, size: 128, glow: '#d98a1f', in: 21.4, out: 25.6 },
    { type: 'zone', lon: -61, lat: -5, rx: 13, ry: 8, color: '#5dff8a', alpha: .4, seed: 7, in: 26.2 },
    { type: 'icon', emoji: '🌳', lon: -62, lat: -6, size: 140, in: 22.2 },
    { type: 'counter', value: 22000, suffix: ' tons', after: 'of phosphorus', x: .5, y: .3, size: 128, glow: '#1faa4b', dur: 1.2, in: 26.0 },
    { type: 'source', text: 'Source: Yu et al. 2015, NASA CALIPSO data', in: 21.4 },
  ],

  // One entry per sentence: [start, end, text]. The engine cuts each into 2-3 word chunks.
  captions: [
    [0.3, 4.4, 'The Amazon is the biggest rainforest on Earth but its soil is surprisingly poor'],
    [4.6, 8.4, 'Heavy rain washes nutrients like phosphorus away year after year'],
    [8.8, 13.4, 'So where does the refill come from? From here, the Sahara'],
    [13.8, 19.2, 'Winds lift dust from an ancient lake bed and carry it west across the Atlantic'],
    [19.6, 25.6, 'About 27.7 million tons of it settle on the Amazon basin every year'],
    [26.0, 30.6, 'carrying about 22,000 tons of phosphorus, roughly what the rain takes away'],
  ],
};