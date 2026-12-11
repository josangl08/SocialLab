import React, { useEffect, useRef } from 'react';
import { useAuthImageSrc } from './useAuthImageSrc';

type AuthImageProps = Omit<React.ImgHTMLAttributes<HTMLImageElement>, 'src'> & {
  src: string | null | undefined;
};

/** `<img>` para imágenes que requieren sesión. Mantiene el contrato de `onError`. */
export const AuthImage: React.FC<AuthImageProps> = ({ src, alt, style, ...props }) => {
  const image = useAuthImageSrc(src ?? null);
  const ref = useRef<HTMLImageElement>(null);

  // Un evento real en el elemento: los `onError` que usan `currentTarget` siguen funcionando
  useEffect(() => {
    if (image.failed) ref.current?.dispatchEvent(new Event('error'));
  }, [image.failed]);

  // Sin `src` el navegador pinta el `alt`. Se oculta con opacidad para que siga siendo accesible
  const loading = !!src && !image.src && !image.failed;

  return (
    <img
      {...props}
      ref={ref}
      src={image.src}
      alt={alt}
      style={loading ? { ...style, opacity: 0 } : style}
    />
  );
};
