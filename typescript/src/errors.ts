/** Typed errors. Every error carries the HTTP status (when there is one) and the server message. */

export class SinapsiError extends Error {
  readonly status?: number;
  readonly body?: unknown;
  constructor(message: string, status?: number, body?: unknown) {
    super(message);
    this.name = new.target.name;
    this.status = status;
    this.body = body;
  }
}

/** No token, a bad token, or a role that does not allow the action (HTTP 401 or 403). */
export class AccessDeniedError extends SinapsiError {}
/** HTTP 404. A space you have no access to also answers 404. */
export class NotFoundError extends SinapsiError {}
/** The page does not exist in your view of the space or wiki. */
export class PageNotFoundError extends NotFoundError {}
/** HTTP 429. `retryAfter` is the number of seconds from the Retry-After header, if sent. */
export class RateLimitedError extends SinapsiError {
  readonly retryAfter?: number;
  constructor(message: string, retryAfter?: number, body?: unknown) {
    super(message, 429, body);
    this.retryAfter = retryAfter;
  }
}
/** HTTP 402: the plan's quota is used up, or the item is outside the plan's viewing window. */
export class QuotaExceededError extends SinapsiError {}
/** HTTP 400 or 422. */
export class InvalidRequestError extends SinapsiError {}
/** HTTP 5xx. */
export class ServerError extends SinapsiError {}
/** Network failure or timeout, no answer from the server. */
export class ConnectionFailedError extends SinapsiError {}
/** An MCP tool answered with an error message that fits no other class. */
export class ToolError extends SinapsiError {}

/**
 * A write was rejected because the page changed after `base_version`. Nothing was written.
 * `currentVersion` is the version to pass as `baseVersion` next time.
 * `changedSectionsNowSay` maps section ids to their current text (up to 300 characters each).
 */
export class ConflictError extends SinapsiError {
  readonly currentVersion?: string;
  readonly changedSectionsNowSay: Record<string, string>;
  readonly fix?: string;
  constructor(
    message: string,
    opts: { currentVersion?: string; changedSectionsNowSay?: Record<string, string>; fix?: string; status?: number; body?: unknown } = {},
  ) {
    super(message, opts.status, opts.body);
    this.currentVersion = opts.currentVersion;
    this.changedSectionsNowSay = opts.changedSectionsNowSay ?? {};
    this.fix = opts.fix;
  }
}
