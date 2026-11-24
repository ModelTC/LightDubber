const paths = {
  plus: 'M12 5v14M5 12h14',
  minus: 'M5 12h14',
  close: 'm6 6 12 12M6 18 18 6',
  play: 'm8 5 11 7-11 7Z',
  stop: 'M6 6h12v12H6z',
  save: 'M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h12l4 4v12a2 2 0 0 1-2 2ZM7 3v6h10V3M7 21v-8h10v8',
  search: 'm21 21-5-5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',
  import: 'M12 16V3m-5 5 5-5 5 5M4 16v5h16v-5',
  download: 'M12 3v13m-5-5 5 5 5-5M4 17v4h16v-4',
  fit: 'M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5M8 8h8v8H8z',
  expand: 'M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5',
  copy: 'M8 8h13v13H8zM16 8V3H3v13h5',
  trash: 'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7',
  help: 'M9 9a3 3 0 0 1 6 0c0 2-3 2-3 4m0 3h.01M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
  nodes: 'M3 3h6v6H3zM15 15h6v6h-6zM9 6h6v12m-6-1h6',
  video: 'M3 5h14v14H3zM17 9l5-3v12l-5-3',
  mic: 'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0ZM5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-4 0h8',
  waveform: 'M3 10v4m4-8v12m5-15v18m5-15v12m4-8v4',
  face: 'M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5M8 9h.01M16 9h.01M8 15c2 3 6 3 8 0',
  text: 'M4 5h16M4 10h12M4 15h16M4 20h9',
  translate: 'M3 5h12M9 2v3M5 5c1 6 4 9 9 11M13 5c-1 6-5 10-10 12M14 21l4-10 4 10m-6-3h4',
  scissors: 'm6 8 15 13M6 16l15-13M8 5a3 3 0 1 1-6 0 3 3 0 0 1 6 0m0 14a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  layers: 'm12 3 10 5-10 5L2 8Zm-10 9 10 5 10-5M2 16l10 5 10-5',
  check: 'm5 12 4 4L19 6',
  error: 'M12 8v5m0 4h.01M12 2 1 22h22Z',
  chevron: 'm9 5 7 7-7 7',
  upload: 'M12 16V3m-5 5 5-5 5 5M4 16v5h16v-5',
  edit: 'm15 3 6 6M3 21l6-1L22 7l-6-6L3 14z',
  link: 'm8 15 8-8M14 4l2-2a4 4 0 0 1 6 6l-4 4M10 20l-2 2a4 4 0 0 1-6-6l4-4',
  folder: 'M3 5h6l2 3h10v13H3z',
  reset: 'M3 10a9 9 0 1 1 2 8M3 3v7h7',
  clock: 'M12 6v6l4 2M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0'
};
export function icon(name, cls = 'icon') {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('class', cls);
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  path.setAttribute('d', paths[name] || paths.nodes);
  svg.append(path);
  return svg;
}
export function fillIcons(scope = document) {
  scope.querySelectorAll('[data-icon]').forEach((el) => el.prepend(icon(el.dataset.icon)));
}
export function nodeIcon(schema) {
  const type = (schema.type + ' ' + schema.title).toLowerCase();
  if (/source|prepare|compose|video/.test(type)) return 'video';
  if (/face|speaker|bind/.test(type)) return 'face';
  if (/translation|translate/.test(type)) return 'translate';
  if (/tts|speech|recognition/.test(type)) return 'mic';
  if (/separat/.test(type)) return 'scissors';
  if (/audio|mix/.test(type)) return 'waveform';
  if (/dialogue|edit/.test(type)) return 'text';
  return 'layers';
}
