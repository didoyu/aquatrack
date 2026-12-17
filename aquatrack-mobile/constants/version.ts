import Constants from 'expo-constants';
import appConfig from '@/app.json';

export const APP_VERSION = Constants.expoConfig?.version ?? appConfig.expo.version;
export const APP_BUILD = Constants.expoConfig?.android?.versionCode ?? appConfig.expo.android.versionCode;
export const APP_VERSION_LABEL = `v${APP_VERSION} (build ${APP_BUILD})`;
