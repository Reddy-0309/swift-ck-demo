/**
 * Encrypted storage for one person on this device (docs/ARCHITECTURE.md §10).
 *
 * The key cannot be exported. Deleting it makes everything else unreadable, even if the browser
 * keeps the bytes for a while.
 */
const NAME = "swift-field";
const STORES = ["meta", "texts", "queue"] as const;
type Store = (typeof STORES)[number];

interface Sealed {
  iv: Uint8Array<ArrayBuffer>;
  data: ArrayBuffer;
}
export type Change = { store: Store; id: string; value?: unknown };

const result = <T>(request: IDBRequest<T>) =>
  new Promise<T>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("storage"));
  });

async function connect(): Promise<IDBDatabase> {
  const request = indexedDB.open(NAME, 1);
  request.onupgradeneeded = () => {
    for (const name of STORES) request.result.createObjectStore(name);
  };
  const db = await result(request);
  db.onversionchange = () => db.close();
  return db;
}

async function withDb<T>(run: (db: IDBDatabase) => Promise<T>): Promise<T> {
  const db = await connect();
  try {
    return await run(db);
  } finally {
    db.close();
  }
}

function commit(db: IDBDatabase, changes: { store: Store; id: string; value?: unknown }[]): Promise<void> {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORES, "readwrite", { durability: "strict" });
    tx.oncomplete = () => resolve();
    tx.onabort = () => reject(tx.error ?? new Error("storage"));
    for (const { store, id, value } of changes) {
      if (value === undefined) tx.objectStore(store).delete(id);
      else tx.objectStore(store).put(value, id);
    }
  });
}

const get = (db: IDBDatabase, store: Store, id: string) => result(db.transaction(store).objectStore(store).get(id) as IDBRequest<unknown>);
const key = async (db: IDBDatabase) => (await get(db, "meta", "key")) as CryptoKey | undefined;

/** The name of the record is part of the seal, so two records cannot be exchanged. */
async function seal(k: CryptoKey, store: Store, id: string, value: unknown): Promise<Sealed> {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const words = new TextEncoder();
  const data = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: words.encode(`${store}/${id}`) }, k, words.encode(JSON.stringify(value)));
  return { iv, data };
}

async function unseal<T>(k: CryptoKey, store: Store, id: string, sealed: Sealed): Promise<T> {
  const data = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv: sealed.iv, additionalData: new TextEncoder().encode(`${store}/${id}`) },
    k,
    sealed.data,
  );
  return JSON.parse(new TextDecoder().decode(data)) as T;
}

export const vault = {
  /** Start again with a new key and nothing else. */
  async create(): Promise<void> {
    const fresh = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
    await vault.wipe();
    await withDb((db) => commit(db, [{ store: "meta", id: "key", value: fresh }]));
  },

  async read<T>(store: Store, id: string): Promise<T | undefined> {
    return withDb(async (db) => {
      const k = await key(db);
      const sealed = (await get(db, store, id)) as Sealed | undefined;
      return k && sealed ? unseal<T>(k, store, id, sealed) : undefined;
    });
  },

  async ids(store: Store): Promise<string[]> {
    return withDb(async (db) => (await result(db.transaction(store).objectStore(store).getAllKeys())).map(String));
  },

  /** All of these or none. Without a value, the record is deleted. Nothing is written once the key is gone. */
  async write(changes: Change[]): Promise<boolean> {
    return withDb(async (db) => {
      const k = await key(db);
      if (!k) return false;
      const sealed = await Promise.all(
        changes.map(async (c) => ({ ...c, value: c.value === undefined ? undefined : await seal(k, c.store, c.id, c.value) })),
      );
      if ((await key(db)) === undefined) return false; // wiped while sealing
      await commit(db, sealed);
      return true;
    });
  },

  async wipe(): Promise<void> {
    await withDb(
      (db) =>
        new Promise<void>((resolve, reject) => {
          const tx = db.transaction(STORES, "readwrite");
          tx.oncomplete = () => resolve();
          tx.onabort = () => reject(tx.error ?? new Error("storage"));
          tx.objectStore("texts").clear();
          tx.objectStore("queue").clear();
          tx.objectStore("meta").delete("key");
          tx.objectStore("meta").delete("copy");
        }),
    );
  },

  /** Somebody signed out here without a connection. It says nothing about who, and survives a wipe. */
  async left(): Promise<boolean> {
    return withDb(async (db) => (await get(db, "meta", "left")) === true).catch(() => false);
  },

  async setLeft(on: boolean): Promise<void> {
    await withDb((db) => commit(db, [{ store: "meta", id: "left", value: on || undefined }])).catch(() => undefined);
  },
};
