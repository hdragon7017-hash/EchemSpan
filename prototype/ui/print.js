// Lossless RGB with 600 dpi default. RGB publication files. SVG remains the editable vector format.
(function(root){
  const encode=s=>new TextEncoder().encode(s);
  function rgb(rgba,width,height){
    if(!Number.isSafeInteger(width)||!Number.isSafeInteger(height)||width<=0||height<=0||width*height*4!==rgba.length)throw Error('Invalid image dimensions');
    const pixels=new Uint8Array(width*height*3);
    for(let i=0,j=0;i<rgba.length;i+=4){
      if(rgba[i+3]!==255)throw Error('Expected a white publication background');
      pixels[j++]=rgba[i];pixels[j++]=rgba[i+1];pixels[j++]=rgba[i+2];
    }
    return pixels;
  }
  function tiff(pixels,w,h,dpi){
    const offset=192,bytes=new Uint8Array(offset+pixels.length),v=new DataView(bytes.buffer);
    let at=0;
    function short(n){v.setUint16(at,n,true);at+=2;}
    function long(n){v.setUint32(at,n,true);at+=4;}
    function tag(id,type,n,value){short(id);short(type);long(n);long(value);}
    short(0x4949);short(42);long(8);short(13);
    tag(256,4,1,w);tag(257,4,1,h);tag(258,3,3,170);
    tag(259,3,1,1);tag(262,3,1,2);tag(273,4,1,offset);tag(277,3,1,3);
    tag(278,4,1,h);tag(279,4,1,pixels.length);tag(282,5,1,176);tag(283,5,1,184);
    tag(284,3,1,1);tag(296,3,1,2);long(0);
    short(8);short(8);short(8);long(dpi);long(1);long(dpi);long(1);
    bytes.set(pixels,offset);return bytes;
  }
  async function pdf(pixels,w,h,dpi){
    const data=await new Response(new Blob([pixels]).stream().pipeThrough(new CompressionStream('deflate'))).arrayBuffer();
    const offsets=[0],parts=[];
    let n=0;
    function push(b){if(typeof b==='string')b=encode(b);parts.push(b);n+=b.byteLength;}
    function object(body){push('');const id=offsets.length;offsets.push(n);push(id+' 0 obj\n'+body);}
    const width=w*72/dpi,height=h*72/dpi;
    push('%PDF-1.4\n');
    object('<< /Type /Catalog /Pages 2 0 R >>\nendobj\n');
    object('<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n');
    object('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 '+width+' '+height+'] /Resources << /XObject << /Im 4 0 R >> >> /Contents 5 0 R >>\nendobj\n');
    object('<< /Type /XObject /Subtype /Image /Width '+w+' /Height '+h+' /BitsPerComponent 8 /ColorSpace /DeviceRGB /Filter /FlateDecode /Length '+data.byteLength+' >>\nstream\n');
    push(data);push('\nendstream\nendobj\n');
    const op='q '+width+' 0 0 '+height+' 0 0 cm /Im Do Q\n';
    object('<< /Length '+op.length+' >>\nstream\n'+op+'endstream\nendobj\n');
    const start=n;
    push('xref\n0 6\n0000000000 65535 f \n');
    for(const offset of offsets.slice(1))push(String(offset).padStart(10,'0')+' 00000 n \n');
    push('trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n'+start+'\n%%EOF\n');
    return new Uint8Array(await new Blob(parts).arrayBuffer());
  }
  root.publicationFile=async function(kind,rgba,w,h,dpi=600){
    if(!Number.isInteger(dpi)||dpi<72||dpi>1200)throw Error("Invalid resolution");
    const pixels=rgb(rgba,w,h);
    if(kind==='tiff')return tiff(pixels,w,h,dpi);
    if(kind==='pdf')return pdf(pixels,w,h,dpi);
    throw Error('Unsupported publication format');
  };
})(typeof window==='undefined'?globalThis:window);
