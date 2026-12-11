import React, { useEffect, useState } from 'react';
import { AuthImage } from '../../media/AuthImage';
import './PostImage.css';

interface PostImageProps {
  src: string | null;
  fallback: React.ReactNode;
}

export const PostImage: React.FC<PostImageProps> = ({ src, fallback }) => {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [src]);

  if (!src || failed) return <>{fallback}</>;
  return (
    <AuthImage
      src={src}
      alt="Vista previa de la publicación"
      loading="lazy"
      className="post-image-thumb"
      onError={() => setFailed(true)}
    />
  );
};
