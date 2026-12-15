// Dropping a cover image onto a page, in any browser, including the older Safari on older Macs.
//
//  * A dropped file goes into the page's file box when the browser allows it (`new DataTransfer()`,
//    Safari 14.1 and later). Older browsers can't do that, so the form is sent with the file
//    attached instead (EncycloCover.send).
//  * A picture dragged from a web page (in Chrome on a Mac, say) arrives as its address, not a file.
//    The server then downloads it (handlers.onUrl). A picture that's embedded in the page itself
//    (a data: address, like Google Images' thumbnails) is turned into a file here.
//  * Some drops (from Finder or Photos) arrive without a file type: the file name's extension decides.
//  * A drop that misses its target would make the browser open the image in place of the page
//    (losing what was typed): that's stopped.
//
// Written in older JavaScript on purpose (no ?. or ??), so one unsupported word can't stop it all.
(function () {
  'use strict';
  var EXTENSIONS = {jpg: 1, jpeg: 1, png: 1, gif: 1, webp: 1};

  function isFileDrag(e) {
    var types = e.dataTransfer && e.dataTransfer.types;
    return !!types && Array.prototype.indexOf.call(types, 'Files') !== -1;
  }

  // 'ok', 'heic' (iPhone photos: not supported) or 'bad'.
  function imageKind(file) {
    var ext = (String(file.name || '').split('.').pop() || '').toLowerCase();
    if (/^image\/(jpeg|pjpeg|png|gif|webp)$/.test(file.type)) return 'ok';
    if (/hei[cf]/.test(file.type) || ext === 'heic' || ext === 'heif') return 'heic';
    if (!file.type || file.type === 'application/octet-stream') return EXTENSIONS[ext] ? 'ok' : 'bad';
    return 'bad';
  }

  // The address of a picture dragged from a web page: the picture itself (its <img src>) if the
  // drag says, else the link that was dragged. A web address, a data:image address, or null.
  function droppedUrl(data) {
    var html = '', list = '';
    try { html = data.getData('text/html') || ''; } catch (err) { /* not offered */ }
    try { list = data.getData('text/uri-list') || data.getData('URL') || ''; } catch (err) { /* not offered */ }
    var candidates = [];
    var img = html.match(/<img[^>]+src\s*=\s*["']([^"']+)["']/i);
    if (img) candidates.push(img[1].replace(/&amp;/g, '&'));
    list.split(/\r?\n/).forEach(function (l) { if (l && l.charAt(0) !== '#') candidates.push(l); });
    for (var i = 0; i < candidates.length; i++) {
      var url = candidates[i].trim();
      if (/^https?:\/\//i.test(url) || /^data:image\//i.test(url)) return url;
    }
    return null;
  }

  // A data:image address -> a File, so it's handled like any dropped file.
  function dataUrlFile(url) {
    return fetch(url).then(function (r) { return r.blob(); }).then(function (blob) {
      var ext = (blob.type.split('/')[1] || 'jpg').replace('jpeg', 'jpg');
      return new File([blob], 'picture.' + ext, {type: blob.type});
    });
  }

  var MESSAGES = {
    heic: 'HEIC photos (the iPhone’s format) can’t be used as covers. In Preview, choose File > Export… ' +
          'and save it as a JPEG, then drop that.',
    bad: 'That file isn’t an image EncycloMedia can use. Use a JPG, PNG, WebP or GIF.',
    none: 'Nothing arrived from that drop. Try Choose file, or drag the image file from Finder.'
  };

  // Make `el` a drop target. handlers.onFile(file), handlers.onUrl(url), handlers.onError(message).
  function zone(el, handlers) {
    var depth = 0;   // dragenter/dragleave also fire for the target's children
    el.addEventListener('dragenter', function (e) { e.preventDefault(); depth++; el.classList.add('over'); });
    el.addEventListener('dragover', function (e) {
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
    });
    el.addEventListener('dragleave', function () { if (--depth <= 0) { depth = 0; el.classList.remove('over'); } });
    el.addEventListener('drop', function (e) {
      e.preventDefault();
      e.stopPropagation();
      depth = 0;
      el.classList.remove('over');
      var data = e.dataTransfer, file = data && data.files && data.files[0];
      if (file) {
        var kind = imageKind(file);
        if (kind === 'ok') handlers.onFile(file); else handlers.onError(MESSAGES[kind]);
        return;
      }
      var url = data && droppedUrl(data);
      if (url && /^data:/i.test(url)) {
        dataUrlFile(url).then(function (picture) {
          var kind = imageKind(picture);
          if (kind === 'ok') handlers.onFile(picture); else handlers.onError(MESSAGES[kind]);
        }, function () { handlers.onError(MESSAGES.none); });
      } else if (url && handlers.onUrl) handlers.onUrl(url);
      else handlers.onError(MESSAGES.none);
    });
  }

  // Put `file` into a file box. False if this browser can't (then use send()).
  function attach(input, file) {
    try {
      var dt = new DataTransfer();
      dt.items.add(file);
      input.files = dt.files;
      return !!(input.files && input.files.length === 1 && input.files[0] === file);
    } catch (err) {
      return false;
    }
  }

  // Send `form` with `file` attached as `name`, then show the page that comes back, just as an
  // ordinary form submission would. `submitter` is the button that was clicked, if any.
  function send(form, name, file, submitter) {
    var data = new FormData(form);
    data.set ? data.set(name, file, file.name) : data.append(name, file, file.name);
    if (submitter && submitter.name) data.append(submitter.name, submitter.value);
    return fetch(form.getAttribute('action') || location.href, {method: 'POST', body: data, credentials: 'same-origin'})
      .then(function (response) {
        return response.text().then(function (html) {
          if (response.url && response.url !== location.href) history.replaceState(null, '', response.url);
          document.open();
          document.write(html);
          document.close();
        });
      });
  }

  // A file dropped beside the target, rather than on it, mustn't replace the page.
  function missed(e) {
    var t = e.target;
    if (!isFileDrag(e) || (t && t.tagName === 'INPUT' && t.type === 'file')) return;
    e.preventDefault();
    if (e.type === 'dragover' && e.dataTransfer) e.dataTransfer.dropEffect = 'none';
  }
  window.addEventListener('dragover', missed);
  window.addEventListener('drop', missed);

  window.EncycloCover = {zone: zone, attach: attach, send: send, imageKind: imageKind, droppedUrl: droppedUrl,
                         MESSAGES: MESSAGES};
})();
