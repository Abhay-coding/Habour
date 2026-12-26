module.exports = ({ config }) => ({
  ...config,
  version: process.env.HARBOR_APP_VERSION || config.version,
  ios: {
    ...config.ios,
    ...(process.env.APPLE_TEAM_ID
      ? { appleTeamId: process.env.APPLE_TEAM_ID }
      : {}),
  },
  android: {
    ...config.android,
    versionCode: Number(process.env.HARBOR_APP_CODE) || 1,
    ...(process.env.GOOGLE_SERVICES_FILE
      ? { googleServicesFile: process.env.GOOGLE_SERVICES_FILE }
      : {}),
  },
  extra: {
    ...config.extra,
    ...(process.env.EAS_PROJECT_ID
      ? { eas: { projectId: process.env.EAS_PROJECT_ID } }
      : {}),
  },
});
