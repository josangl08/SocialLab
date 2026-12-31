import React, { useEffect, useRef, useState } from 'react';
import { randomArtIndex } from './placeholderArt';
import { useAuthImageSrc } from './useAuthImageSrc';
import './AuthImage.css';

/** Píxel vacío: sin `src`, un `<img>` con `alt` pinta el icono de imagen rota sobre la ilustración */
const BLANK = 'data:image/gif;base64,R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==';

type AuthImageProps = Omit<React.ImgHTMLAttributes<HTMLImageElement>, 'src'> & {
  src: string | null | undefined;
  /** Ilustración del boceto mientras llega la foto (solo Planner) */
  placeholderArt?: boolean;
};

/** `<img>` para imágenes que requieren sesión. Mantiene el contrato de `onError`. */
export const AuthImage: React.FC<AuthImageProps> = ({
  src, alt, style, className, placeholderArt, onLoad, onError, ...props
}) => {
  const [art] = useState(randomArtIndex);
  const ref = useRef<HTMLImageElement>(null);
  // `loading="lazy"` no frena el `fetch` con sesión: la petición solo sale cuando la imagen
  // está cerca de la pantalla. Sin IntersectionObserver se pide de inmediato.
  const lazy = props.loading === 'lazy' && typeof IntersectionObserver !== 'undefined';
  const [near, setNear] = useState(!lazy);
  useEffect(() => {
    if (!lazy || near || !ref.current) return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) setNear(true);
    }, { rootMargin: '300px' });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [lazy, near]);
  const image = useAuthImageSrc(src ?? null, near);

  // Un evento real en el elemento: los `onError` que usan `currentTarget` siguen funcionando
  useEffect(() => {
    if (image.failed) ref.current?.dispatchEvent(new Event('error'));
  }, [image.failed]);

  // La ilustración sigue hasta que la foto está descargada, también en las URL sin sesión
  const [shownSrc, setShownSrc] = useState<string>();
  // Sin `src` el navegador pinta el `alt`: se deja transparente, para que siga siendo accesible
  const loading = !!src && !image.failed && (!image.src || (!!placeholderArt && shownSrc !== image.src));

  return (
    <img
      {...props}
      ref={ref}
      src={image.src ?? (loading && placeholderArt ? BLANK : undefined)}
      alt={alt}
      // El píxel vacío no cuenta como foto cargada
      onLoad={e => { if (!image.src) return; setShownSrc(image.src); onLoad?.(e); }}
      onError={e => { setShownSrc(image.src); onError?.(e); }}
      className={loading && placeholderArt ? `${className ?? ''} sl-img-loading sl-img-art--${art}`.trim() : className}
      style={loading && !placeholderArt ? { ...style, opacity: 0 } : style}
    />
  );
};
