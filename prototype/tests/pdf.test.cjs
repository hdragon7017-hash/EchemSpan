'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {exportVectorPdf} = require('../ui/pdf.js');

test('exports SVG through the native PDF renderer and preserves raw bytes', async () => {
  const scene = {name: 'plot'};
  globalThis.EchemVector = value => { assert.equal(value, scene); return '<svg>plot</svg>'; };
  const input = Uint8Array.from([0, 37, 80, 68, 70, 45, 49, 0]);
  const result = await exportVectorPdf(scene, async (command, args) => {
    assert.equal(command, 'workspace_vector_pdf');
    assert.deepEqual(args, {svg:'<svg>plot</svg>'});
    return input.subarray(1, 7);
  });
  assert.deepEqual([...result], [37,80,68,70,45,49]);
});

test('rejects malformed native output and propagates errors', async () => {
  globalThis.EchemVector = () => '<svg/>';
  await assert.rejects(exportVectorPdf({}, async () => new ArrayBuffer(1)), /Invalid PDF/);
  await assert.rejects(exportVectorPdf({}, async () => { throw new Error('failed'); }), /failed/);
});
