'use strict';
// Use the same full-resolution vector scene as SVG export and request a PDF
// from the native WebView2 renderer. Tauri returns raw bytes as an ArrayBuffer.
(function (root) {
  async function exportVectorPdf(scene, invoke) {
    if (typeof invoke !== 'function' || typeof root.EchemVector !== 'function') {
      throw new Error('Vector PDF renderer is unavailable');
    }
    let svg=root.EchemVector(scene);
    // The PDF host expresses the paper size in units of 1/200 in. Keep
    // viewBox unchanged so SVG, screen and PDF use the same coordinates.
    if(scene.paperInches){
      const [w,h]=scene.paperInches;
      if(![w,h].every(v=>Number.isFinite(v)&&v>=1&&v<=30))throw Error('Invalid page dimensions');
      svg=svg.replace(/ width="[^"]+" height="[^"]+"/,' width="'+(200*w)+'" height="'+(200*h)+'"');
    }
    const raw = await invoke('workspace_vector_pdf', {svg});
    const bytes = raw instanceof ArrayBuffer ? new Uint8Array(raw) :
      ArrayBuffer.isView(raw) ? new Uint8Array(raw.buffer, raw.byteOffset, raw.byteLength) :
      Array.isArray(raw) ? Uint8Array.from(raw) : null;
    if (!bytes || bytes.length < 5 || bytes[0] !== 37 || bytes[1] !== 80 ||
        bytes[2] !== 68 || bytes[3] !== 70 || bytes[4] !== 45) {
      throw new Error('Invalid PDF returned by renderer');
    }
    return bytes;
  }
  root.exportVectorPdf = exportVectorPdf;
  if (typeof module !== 'undefined') module.exports = {exportVectorPdf};
})(typeof window === 'undefined' ? globalThis : window);
