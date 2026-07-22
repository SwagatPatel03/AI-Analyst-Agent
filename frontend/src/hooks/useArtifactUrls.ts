import { useEffect, useState } from 'react';

import { reportService } from '../services/reportService';


/** Load protected artifacts with the API client's bearer token. */
export const useArtifactUrls = (artifactPaths: string[]): Record<string, string> => {
  const [urls, setUrls] = useState<Record<string, string>>({});

  useEffect(() => {
    let active = true;
    const objectUrls: string[] = [];

    const loadArtifacts = async () => {
      try {
        const entries = await Promise.all(
          artifactPaths.map(async (artifactPath) => {
            const blob = await reportService.getArtifact(artifactPath);
            const objectUrl = URL.createObjectURL(blob);
            objectUrls.push(objectUrl);
            return [artifactPath, objectUrl] as const;
          }),
        );

        if (active) {
          setUrls(Object.fromEntries(entries));
        }
      } catch (error) {
        console.error('Failed to load protected artifacts:', error);
      }
    };

    setUrls({});
    if (artifactPaths.length > 0) {
      void loadArtifacts();
    }

    return () => {
      active = false;
      objectUrls.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [artifactPaths]);

  return urls;
};
