import { describe, test, expect } from 'vitest';
import { driveThumbnailUrl, isStorageVideo, postOriginalUrl, postThumbnailUrl } from '../api/media';

describe('api/media', () => {
  test('postThumbnailUrl incluye size y v, sin token=', () => {
    const url = postThumbnailUrl({ id: 42, media_url: null, drive_file_id: 'file-1' }, 160)!;
    expect(url).toMatch(/\/api\/posts\/42\/thumbnail\?size=160&v=[a-z0-9]+$/);
    expect(url).not.toContain('token=');
  });

  test('la versión cambia cuando cambia la imagen del post', () => {
    const a = postThumbnailUrl({ id: 42, drive_file_id: 'file-1' });
    const b = postThumbnailUrl({ id: 42, drive_file_id: 'file-2' });
    const c = postThumbnailUrl({ id: 42, media_url: 'https://s.test/a.jpg', drive_file_id: 'file-1' });
    expect(new Set([a, b, c]).size).toBe(3);
  });

  test('la versión no cambia si solo cambia la firma de la URL de Instagram', () => {
    const a = postThumbnailUrl({ id: 42, media_url: 'https://cdn.test/v/1_n.jpg?oh=a&oe=1' });
    const b = postThumbnailUrl({ id: 42, media_url: 'https://cdn.test/v/1_n.jpg?oh=b&oe=2' });
    expect(a).toBe(b);
  });

  test('sin imagen o vídeo de Storage no hay miniatura', () => {
    expect(postThumbnailUrl({ id: 1 })).toBeNull();
    expect(postThumbnailUrl({ id: 1, media_url: 'https://s.test/reel.MP4' })).toBeNull();
    expect(isStorageVideo('https://s.test/a.mov?x=1')).toBe(true);
  });

  test('un vídeo con portada de Instagram tiene miniatura, también sin media_url', () => {
    const cover = 'https://cdn.test/cover.jpg';
    expect(postThumbnailUrl({ id: 1, media_url: 'https://cdn.test/reel.mp4', media_thumbnail_url: cover }))
      .toContain('/api/posts/1/thumbnail');
    expect(postThumbnailUrl({ id: 2, media_url: null, media_thumbnail_url: cover }))
      .toContain('/api/posts/2/thumbnail');
  });

  test('con miniatura guardada usa Storage directamente, sin backend', () => {
    const base = 'https://p.supabase.co/storage/v1/object/public/thumbnails/u1/42/abc';
    const post = { id: 42, drive_file_id: 'file-1', thumbnail_url_base: base };
    expect(postThumbnailUrl(post, 160)).toBe(`${base}_160.webp`);
    expect(postThumbnailUrl(post, 640)).toBe(`${base}_640.webp`);
  });

  test('sin miniatura guardada pide el endpoint, que la genera', () => {
    const url = postThumbnailUrl({ id: 42, drive_file_id: 'file-1', thumbnail_url_base: null }, 320)!;
    expect(url).toContain('/api/posts/42/thumbnail?size=320');
    expect(url).not.toContain('token=');
  });

  test('driveThumbnailUrl pide el tamaño indicado sin token=', () => {
    const url = driveThumbnailUrl('file-abc', 160);
    expect(url).toContain('/api/drive/files/file-abc/image?size=160');
    expect(url).not.toContain('token=');
  });

  test('postOriginalUrl: Storage directo, Drive por el proxy sin size ni token=', () => {
    expect(postOriginalUrl({ id: 1, media_url: 'https://s.test/a.jpg', drive_file_id: 'f' })).toBe('https://s.test/a.jpg');
    const driveOrig = postOriginalUrl({ id: 1, drive_file_id: 'f' });
    expect(driveOrig).toMatch(/\/api\/drive\/files\/f\/image$/);
    expect(driveOrig).not.toContain('token=');
    expect(postOriginalUrl({ id: 1 })).toBeNull();
  });
});
