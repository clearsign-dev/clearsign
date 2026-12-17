import { getDocumentAsync, type DocumentPickerAsset } from 'expo-document-picker';
import { File, FileMode, Paths } from 'expo-file-system';

// Only these messages can cross into the UI. Native exceptions can include paths.
export class ImportError extends Error {}

const unreadable = 'ClearSign could not read the selected file. Choose a local JSON file.';
const changed = 'The file is empty or its size could not be verified. Choose the file again.';

// Both Expo 58 pickers use <cache>/DocumentPicker/<random UUID>.<extension>.
// Even an extensionless selection gets a trailing dot. Never use asset.name as a path.
const pickerName = /^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}\./i;

function pickerDirectory(): string {
  const cache = Paths.cache.uri.replace(/\/$/, '');
  if (!cache.startsWith('file:///') || /[\\?#%\x00-\x1f]/.test(cache) ||
      cache.slice('file:///'.length).split('/').some(part => !part || part === '.' || part === '..')) {
    throw new ImportError(unreadable);
  }
  return cache + '/DocumentPicker/';
}

function isPickerCopy(uri: string, directory: string): boolean {
  if (typeof uri !== 'string' || !uri.startsWith(directory)) return false;
  const name = uri.slice(directory.length);
  const prefix = pickerName.exec(name);
  if (!prefix) return false;
  try {
    // Reject nested paths, URI components, escapes that could be decoded twice,
    // and any extra dot. Only the extension can come from the original name.
    const extension = decodeURIComponent(name.slice(prefix[0].length));
    return !/[.\/\\?#%\x00-\x1f\x7f]/.test(extension);
  } catch {
    return false;
  }
}

function checkedFile(uri: string): File {
  const file = new File(uri);
  // File.delete() can remove a directory recursively. Recheck synchronously
  // before deletion, even if we checked the path before an asynchronous read.
  const info = Paths.info(uri);
  if (file.uri !== uri || !file.exists || !info.exists || info.isDirectory !== false) {
    throw new ImportError(unreadable);
  }
  return file;
}

function decodeUtf8(bytes: Uint8Array<ArrayBuffer>): string {
  let decoder: TextDecoder | undefined;
  try {
    decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });
  } catch {
    // Some React Native runtimes do not provide these decoder options.
  }
  if (decoder?.fatal && decoder.ignoreBOM) return decoder.decode(bytes);

  // ECMAScript's URI decoder also requires strict UTF-8. Escape literal percent
  // signs and non-ASCII bytes, then decode once so characters can span blocks.
  const blocks: string[] = [];
  for (let i = 0; i < bytes.length; i += 4096) {
    const block = String.fromCharCode(...bytes.subarray(i, i + 4096));
    blocks.push(block.replace(/[%\x80-\xff]/g, c => '%' + c.charCodeAt(0).toString(16)));
  }
  return decodeURIComponent(blocks.join(''));
}

async function readCopy(file: File, reportedSize: number | undefined, maxBytes: number): Promise<string> {
  const size = file.size;
  if (size > maxBytes || (reportedSize != null && reportedSize > maxBytes)) {
    throw new ImportError(`The selected file exceeds the ${maxBytes.toLocaleString()}-byte limit.`);
  }
  // Android providers can omit size. A missing or zero *local* size is never usable.
  if (!Number.isSafeInteger(size) || size <= 0 || (reportedSize != null && reportedSize !== size)) {
    throw new ImportError(changed);
  }

  const handle = file.open(FileMode.ReadOnly);
  try {
    if (handle.size !== size) throw new ImportError(changed);
    const bytes = new Uint8Array(size);
    let offset = 0;
    while (offset < size) {
      const length = Math.min(64 * 1024, size - offset);
      const chunk = await handle.readBytes(length);
      if (!chunk.length || chunk.length > length) throw new ImportError(changed);
      bytes.set(chunk, offset);
      offset += chunk.length;
    }
    // Probe EOF without accepting a prefix. Check the descriptor position too:
    // Android can return a full-sized buffer after a concurrent truncation.
    if ((await handle.readBytes(1)).length !== 0 || handle.offset !== size || handle.size !== size) {
      throw new ImportError(changed);
    }
    try {
      // Preserve a leading BOM, whitespace, duplicate keys and exact number text for Rust.
      return decodeUtf8(bytes);
    } catch {
      throw new ImportError('The selected file must contain valid UTF-8 text.');
    }
  } finally {
    handle.close();
  }
}

/** Resolves only after cleanup, even when the screen has discarded the request. */
export async function pickJsonFile(maxBytes: number): Promise<string | null> {
  if (!Number.isSafeInteger(maxBytes) || maxBytes < 1 || maxBytes > 1024 * 1024) {
    throw new RangeError('Invalid file import limit.');
  }
  try {
    const directory = pickerDirectory();
    // Expo makes its private copy before returning. The byte limit applies to our read.
    const result = await getDocumentAsync({
      type: ['application/json', 'text/json', 'text/plain'],
      multiple: false,
      copyToCacheDirectory: true,
    });
    const assets: DocumentPickerAsset[] = Array.isArray(result.assets) ? result.assets : [];
    const copies = new Set<string>();
    try {
      for (const asset of assets) {
        const uri = asset?.uri;
        if (isPickerCopy(uri, directory)) copies.add(uri);
      }
      if (result.canceled === true) return null;
      if (result.canceled !== false || assets.length !== 1 || copies.size !== 1) {
        throw new ImportError('Choose one local JSON file that ClearSign can copy into its cache.');
      }
      const [uri] = copies;
      return await readCopy(checkedFile(uri), assets[0].size, maxBytes);
    } finally {
      // Android may return ClipData even for a single-file request. A failure
      // cleaning one copy must not prevent cleanup of the others.
      let failed = false;
      for (const uri of copies) {
        try {
          checkedFile(uri).delete();
        } catch {
          failed = true;
        }
      }
      if (failed) throw new ImportError('ClearSign could not remove the temporary import copy.');
    }
  } catch (error) {
    if (error instanceof ImportError) throw error;
    throw new Error(unreadable);
  }
}
