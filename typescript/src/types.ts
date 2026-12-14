export type Json = Record<string, any>;

export interface Space { id: string; name: string; role?: string; raw: Json }
export interface PublicWiki { id: string; name: string; description: string; lang?: string; pages?: number; tags: string[]; raw: Json }
export interface Page { slug: string; title: string; body: string; version?: string; backlinks: string[]; raw: Json }
export interface PageHit { slug: string; title: string; summary: string; raw: Json }
export interface SearchResult { chunkId: string; page: string; text: string; section?: string; date?: string; via?: string; weight?: number }
export interface SearchResponse { results: SearchResult[]; raw: string }
export interface Answer { answer: string; citations: Json[]; frontier: Json[]; raw: Json }
/** A source of a page. `readOn` is the date it was read, YYYY-MM-DD. */
export interface Source { url: string; readOn?: string; note?: string }
export interface WriteResult {
  space?: string;
  slug: string;
  version?: string;
  carried: number;
  fresh: number;
  retired: number;
  unchanged: boolean;
  attempts: number;
  raw: Json;
}
