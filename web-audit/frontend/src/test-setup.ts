function readBlob(blob: Blob, mode: 'arrayBuffer' | 'text'): Promise<ArrayBuffer | string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(reader.error)
    reader.onload = () => resolve(reader.result as ArrayBuffer | string)
    if (mode === 'arrayBuffer') reader.readAsArrayBuffer(blob)
    else reader.readAsText(blob)
  })
}

if (!Blob.prototype.arrayBuffer) {
  Object.defineProperty(Blob.prototype, 'arrayBuffer', {
    value(this: Blob) { return readBlob(this, 'arrayBuffer') as Promise<ArrayBuffer> },
  })
}

if (!Blob.prototype.text) {
  Object.defineProperty(Blob.prototype, 'text', {
    value(this: Blob) { return readBlob(this, 'text') as Promise<string> },
  })
}

function blobStream(blob: Blob): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      void readBlob(blob, 'arrayBuffer').then(
        (buffer) => { controller.enqueue(new Uint8Array(buffer as ArrayBuffer)); controller.close() },
        (error) => controller.error(error),
      )
    },
  })
}

if (!Blob.prototype.stream) {
  Object.defineProperty(Blob.prototype, 'stream', {
    value(this: Blob) {
      return blobStream(this)
    },
  })
}

if (!HTMLElement.prototype.scrollIntoView) {
  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { value() {} })
}
