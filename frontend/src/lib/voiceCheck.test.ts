/**
 * The window answers only its owner's voice — including the short phrases that
 * used to skip the check and the local Whisper ears that never checked (#81).
 *
 * The server side of this (voice_id, MIN_SECONDS, the 0.30 cut-off) is covered
 * by tests/test_voice_id.py; here we cover what the window does with the answer.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { checkNoAudio, checkOwnerPcm, ignoredNote, verdict } from './voiceCheck';

const OWNER = { owner: true, short: false };

type FetchArgs = [string, RequestInit];

/** fetch stub that answers `body`, remembering how it was called. */
function stubFetch(body: unknown) {
  const mock = vi.fn(async (..._args: FetchArgs) => ({ json: async () => body }));
  vi.stubGlobal('fetch', mock);
  return mock;
}

beforeEach(() => {
  vi.spyOn(console, 'info').mockImplementation(() => {});
  vi.spyOn(console, 'warn').mockImplementation(() => {});
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('checkOwnerPcm', () => {
  it('posts the PCM and rejects a voice that is not the owner', async () => {
    const fetchMock = stubFetch({ owner: false, score: 0.1 });
    const pcm = new Int16Array(16000);

    expect(await checkOwnerPcm(pcm, 16000)).toEqual({ owner: false, short: false });

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/v1/ultron/voice/check?rate=16000');
    expect(init.method).toBe('POST');
    expect(init.body).toBe(pcm);
    expect((init.headers as Record<string, string>)['Content-Type']).toBe('application/octet-stream');
  });

  it('accepts the owner, and a clip the server was too short to judge', async () => {
    stubFetch({ owner: true, score: 0.42 });
    expect(await checkOwnerPcm(new Int16Array(16000), 16000)).toEqual(OWNER);

    // voice_id.MIN_SECONDS: score is null and the server says owner.
    stubFetch({ owner: true, score: null });
    expect(await checkOwnerPcm(new Int16Array(3200), 16000)).toEqual(OWNER);
  });

  it('rejects a short clip the server refuses while a yes is pending', async () => {
    stubFetch({ owner: false, score: null, too_short: true });
    expect(await checkOwnerPcm(new Int16Array(3200), 16000)).toEqual({ owner: false, short: true });
  });

  it('gives up on a hung server and fails open', async () => {
    // fetch only settles when the timeout aborts it.
    const fetchMock = vi.fn(
      (_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => {
          const s = init.signal!;
          if (s.aborted) reject(s.reason);
          else s.addEventListener('abort', () => reject(s.reason));
        }),
    );
    vi.stubGlobal('fetch', fetchMock);
    vi.spyOn(AbortSignal, 'timeout').mockImplementation(() => AbortSignal.abort(new DOMException('timed out', 'TimeoutError')));

    expect(await checkNoAudio()).toEqual(OWNER);
    expect(AbortSignal.timeout).toHaveBeenCalledWith(2000);
  });

  it('fails open when the check itself breaks', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new Error('server unreachable');
      }),
    );
    expect(await checkOwnerPcm(new Int16Array(16000), 16000)).toEqual(OWNER);
  });
});

describe('verdict', () => {
  it('reads the answer that comes with the words of local Whisper (#81)', () => {
    expect(verdict({ owner: false })).toEqual({ owner: false, short: false });
    expect(verdict({ owner: false, too_short: true })).toEqual({ owner: false, short: true });
    expect(verdict({})).toEqual(OWNER);
  });
});

describe('checkNoAudio', () => {
  it('asks the server with an empty clip instead of answering anyone (#81)', async () => {
    // The browser ears heard a sentence but there is no mic audio for it.
    const fetchMock = stubFetch({ owner: false, score: null, too_short: true });
    expect(await checkNoAudio()).toEqual({ owner: false, short: true });
    expect((fetchMock.mock.calls[0][1].body as Int16Array).length).toBe(0);

    stubFetch({ owner: true, score: null }); // nothing pending: it passes
    expect(await checkNoAudio()).toEqual(OWNER);
  });
});

describe('ignoredNote', () => {
  it('asks for a longer answer only when the clip was too short', () => {
    expect(ignoredNote('sì', { owner: false, short: false })).toBe('Ignorato “sì” (non è la tua voce).');
    expect(ignoredNote('sì', { owner: false, short: true })).toContain('sì, per favore, Ultron');
    expect(ignoredNote('sì', { owner: false, short: true })).toContain('scrivilo');
  });
});
