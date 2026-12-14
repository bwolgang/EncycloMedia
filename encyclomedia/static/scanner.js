/*
 * EncycloMedia barcode scanner.
 *
 *   EncycloScanner.open({onCode: code => ..., zxingUrl: '/static/vendor/zxing-….min.js'})
 *
 * Shows the camera in a dialog and calls onCode with the first barcode it's sure of: an
 * ISBN (EAN-13 starting 978/979), EAN-13, EAN-8, UPC-A or UPC-E, with its check digit verified
 * and read the same way twice, so a smudged or half-seen code isn't reported.
 *
 * Reading uses the browser's own BarcodeDetector where there is one (Chrome and Edge on a Mac
 * or Android) and otherwise the bundled ZXing library (Windows, Linux, Firefox, Safari).
 * Without a camera, "Use a photo" reads the code from a picture instead.
 * Live cameras only work on secure pages; EncycloMedia's own address (127.0.0.1) counts as one, but its
 * address on the Wi-Fi (for phones) doesn't, so there the phone's camera app is opened to take a photo.
 */
(() => {
  const FORMATS = ['ean_13', 'ean_8', 'upc_a', 'upc_e'];
  let dlg, video, statusEl, camSelect, photoInput, stream = null, stopLoop = null, opts = {}, zxingLoad = null;

  // GTIN check digit (EAN-8, UPC-A, EAN-13): weights 3,1,3,1… from the right, before the check digit.
  function checkDigitOk(code) {
    if (!/^\d+$/.test(code)) return false;
    const digits = code.split('').map(Number), check = digits.pop();
    const sum = digits.reverse().reduce((s, d, i) => s + d * (i % 2 === 0 ? 3 : 1), 0);
    return (10 - (sum % 10)) % 10 === check;
  }
  // UPC-E is a squeezed UPC-A: expand it so its check digit can be verified.
  function upcEToA(e) {
    if (!/^[01]\d{7}$/.test(e)) return null;
    const [s, d1, d2, d3, d4, d5, d6, c] = e.split('');
    let body;
    if ('012'.includes(d6)) body = `${d1}${d2}${d6}0000${d3}${d4}${d5}`;
    else if (d6 === '3') body = `${d1}${d2}${d3}00000${d4}${d5}`;
    else if (d6 === '4') body = `${d1}${d2}${d3}${d4}00000${d5}`;
    else body = `${d1}${d2}${d3}${d4}${d5}0000${d6}`;
    return s + body + c;
  }
  function valid(code) {
    if (code.length === 8 && /^[01]/.test(code) && upcEToA(code) && checkDigitOk(upcEToA(code))) return true;
    return [8, 12, 13].includes(code.length) && checkDigitOk(code);
  }

  function build() {
    dlg = document.createElement('dialog');
    dlg.className = 'scanner';
    dlg.innerHTML = `
      <div class="scan-head"><b>Scan a barcode</b>
        <button type="button" class="scan-x" aria-label="Close">✕</button></div>
      <div class="scan-view"><video playsinline muted></video><div class="scan-frame" aria-hidden="true"></div></div>
      <p class="scan-status" role="status">Starting the camera…</p>
      <div class="scan-foot">
        <select class="scan-cam" hidden aria-label="Camera"></select>
        <label class="btn scan-photo">Use a photo<input type="file" accept="image/*" capture="environment" hidden></label>
        <button type="button" class="scan-cancel">Cancel</button>
      </div>`;
    document.body.appendChild(dlg);
    video = dlg.querySelector('video');
    statusEl = dlg.querySelector('.scan-status');
    camSelect = dlg.querySelector('.scan-cam');
    photoInput = dlg.querySelector('input[type=file]');
    dlg.querySelector('.scan-x').addEventListener('click', close);
    dlg.querySelector('.scan-cancel').addEventListener('click', close);
    dlg.addEventListener('cancel', e => { e.preventDefault(); close(); });   // Escape
    dlg.addEventListener('click', e => { if (e.target === dlg) close(); });  // the backdrop
    camSelect.addEventListener('change', () => start(camSelect.value));
    photoInput.addEventListener('change', () => { if (photoInput.files[0]) readPhoto(photoInput.files[0]); });
  }

  const say = (text, bad = false) => { statusEl.textContent = text; statusEl.classList.toggle('bad', bad); };

  function stopCamera() {
    if (stopLoop) { stopLoop(); stopLoop = null; }
    if (stream) { stream.getTracks().forEach(t => t.stop()); stream = null; }
    video.srcObject = null;
  }
  function close() {
    stopCamera();
    if (dlg.open) dlg.close();
    if (opts.onClose) opts.onClose();
  }
  function beep() {
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)(), o = ctx.createOscillator(), g = ctx.createGain();
      o.frequency.value = 1320; g.gain.value = 0.08;
      o.connect(g); g.connect(ctx.destination); o.start(); o.stop(ctx.currentTime + 0.09);
      o.onended = () => ctx.close();
    } catch (e) { /* no sound is fine */ }
  }
  function found(code) {
    if (!dlg.open) return;   // already finished (or cancelled)
    beep();
    if (navigator.vibrate) navigator.vibrate(60);
    stopCamera();
    dlg.close();
    opts.onCode(code);
  }

  // Report a code only once it's been read the same way twice in a row.
  function confirmer() {
    let last = null, count = 0;
    return raw => {
      const code = String(raw || '').replace(/\D/g, '');
      if (!valid(code)) return;
      count = code === last ? count + 1 : 1;
      last = code;
      if (count >= 2) found(code);
    };
  }

  async function nativeDetector() {
    if (!('BarcodeDetector' in window)) return null;
    try {
      const supported = await BarcodeDetector.getSupportedFormats();
      const formats = FORMATS.filter(f => supported.includes(f));
      return formats.includes('ean_13') ? new BarcodeDetector({formats}) : null;
    } catch (e) { return null; }
  }
  function loadZxing() {
    if (window.ZXing) return Promise.resolve(window.ZXing);
    zxingLoad = zxingLoad || new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = opts.zxingUrl;
      s.onload = () => resolve(window.ZXing);
      s.onerror = () => { zxingLoad = null; reject(new Error('The barcode reader could not be loaded.')); };
      document.head.appendChild(s);
    });
    return zxingLoad;
  }
  // ZXing reads one picture at a time: frames are drawn into a small canvas first, because
  // decoding full-size camera frames is slow enough to freeze the page on an ordinary laptop.
  function zxingDecoder(ZX, tryHarder) {
    const hints = new Map();
    hints.set(ZX.DecodeHintType.POSSIBLE_FORMATS,
      [ZX.BarcodeFormat.EAN_13, ZX.BarcodeFormat.EAN_8, ZX.BarcodeFormat.UPC_A, ZX.BarcodeFormat.UPC_E]);
    if (tryHarder) hints.set(ZX.DecodeHintType.TRY_HARDER, true);
    const reader = new ZX.MultiFormatReader();
    reader.setHints(hints);
    return canvas => {
      try {
        const bitmap = new ZX.BinaryBitmap(new ZX.HybridBinarizer(new ZX.HTMLCanvasElementLuminanceSource(canvas)));
        return reader.decodeWithState(bitmap).getText();
      } catch (e) { return null; }   // NotFoundException: no barcode in this picture
      finally { reader.reset(); }
    };
  }
  // Draw part of a video frame or image (sx, sy, sw, sh) into a canvas at most maxW wide.
  function drawScaled(canvas, source, sx, sy, sw, sh, maxW) {
    const scale = Math.min(1, maxW / sw);
    canvas.width = Math.round(sw * scale); canvas.height = Math.round(sh * scale);
    const ctx = canvas.getContext('2d', {willReadFrequently: true});
    ctx.drawImage(source, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
    return canvas;
  }

  async function listCameras(currentId) {
    try {
      const cams = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'videoinput');
      camSelect.hidden = cams.length < 2;
      camSelect.replaceChildren(...cams.map((c, i) => {
        const o = document.createElement('option');
        o.value = c.deviceId; o.textContent = c.label || `Camera ${i + 1}`;
        o.selected = c.deviceId === currentId;
        return o;
      }));
    } catch (e) { camSelect.hidden = true; }
  }

  async function start(deviceId) {
    stopCamera();
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      // Browsers only share a live camera with secure pages, which a phone on the Wi-Fi address isn't.
      // Photos always work: the camera app opens, and the barcode is read from the picture.
      say('Take a photo of the barcode (tap Use a photo): it\'s read from the picture.');
      return;
    }
    say('Starting the camera…');
    try {
      stream = await navigator.mediaDevices.getUserMedia({audio: false, video: deviceId
        ? {deviceId: {exact: deviceId}, width: {ideal: 1280}, height: {ideal: 720}}
        : {facingMode: {ideal: 'environment'}, width: {ideal: 1280}, height: {ideal: 720}}});
    } catch (e) {
      const why = e.name === 'NotAllowedError' ? 'Camera access was blocked. Allow it in the browser\'s address bar, ' +
                                                 'or use a photo instead.'
        : e.name === 'NotFoundError' ? 'No camera was found. Use a photo instead.'
        : e.name === 'NotReadableError' ? 'The camera is in use by another app. Close it, or use a photo instead.'
        : `The camera couldn't start (${e.message || e.name}). Use a photo instead.`;
      say(why, true);
      return;
    }
    if (!dlg.open) { stopCamera(); return; }   // closed while the browser was asking permission
    listCameras(stream.getVideoTracks()[0]?.getSettings().deviceId);
    video.srcObject = stream;
    await video.play().catch(() => {});
    say('Hold the barcode inside the box, about a hand\'s width from the camera.');
    const accept = confirmer();
    const native = await nativeDetector();
    if (native) {
      let running = true;
      stopLoop = () => { running = false; };
      const tick = async () => {
        if (!running) return;
        try { (await native.detect(video)).forEach(b => accept(b.rawValue)); } catch (e) { /* frame not ready */ }
        if (running) setTimeout(tick, 120);
      };
      tick();
      return;
    }
    try {
      const decode = zxingDecoder(await loadZxing(), false);
      const canvas = document.createElement('canvas');
      let running = true, n = 0;
      stopLoop = () => { running = false; };
      const tick = () => {
        if (!running) return;
        const w = video.videoWidth, h = video.videoHeight;
        if (w && h) {
          // Mostly the middle of the picture (where the box is); every third try, the whole frame.
          const whole = n++ % 3 === 2;
          const sw = whole ? w : w * 0.8, sh = whole ? h : h * 0.5;
          accept(decode(drawScaled(canvas, video, (w - sw) / 2, (h - sh) / 2, sw, sh, 800)));
        }
        if (running) setTimeout(tick, 150);
      };
      tick();
    } catch (e) { say(e.message, true); }
  }

  async function readPhoto(file) {
    stopCamera();
    say('Reading the photo…');
    try {
      const native = await nativeDetector();
      let code = null;
      if (native) {
        const bitmap = await createImageBitmap(file);
        code = (await native.detect(bitmap)).map(b => b.rawValue.replace(/\D/g, '')).find(valid);
      }
      if (!code) {
        // Try the photo as it is, then turned a quarter (a portrait photo of a sideways barcode).
        const decode = zxingDecoder(await loadZxing(), true);
        const img = await createImageBitmap(file);
        const canvas = drawScaled(document.createElement('canvas'), img, 0, 0, img.width, img.height, 1600);
        const turned = document.createElement('canvas');
        turned.width = canvas.height; turned.height = canvas.width;
        const ctx = turned.getContext('2d', {willReadFrequently: true});
        ctx.translate(turned.width, 0); ctx.rotate(Math.PI / 2); ctx.drawImage(canvas, 0, 0);
        code = [decode(canvas), decode(turned)].map(t => String(t || '').replace(/\D/g, '')).find(valid) || null;
      }
      if (code) found(code);
      else say('No barcode found in that photo. Try again closer up, with the whole barcode sharp and in frame.', true);
    } catch (e) {
      say(`That photo couldn't be read (${e.message || e}).`, true);
    } finally {
      photoInput.value = '';
    }
  }

  window.EncycloScanner = {
    valid, upcEToA,
    open(options) {
      opts = options || {};
      if (!dlg) build();
      dlg.showModal();
      // No live camera here (e.g. a phone on the Wi-Fi address): open the camera app straight away,
      // while the tap that opened the scanner still counts as the person's choice.
      if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) photoInput.click();
      start(null);
    },
  };
})();
