import { useEffect } from 'react';
import { StyleSheet, useWindowDimensions, View } from 'react-native';
import Animated, {
  Easing,
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withRepeat,
  withTiming,
} from 'react-native-reanimated';
import { useThemeStore } from '@/store/theme';

const FLAKES = [
  { x: 0.06, size: 6, duration: 7600, delay: 0, drift: 14, opacity: 0.55 },
  { x: 0.16, size: 4, duration: 9200, delay: 1100, drift: -12, opacity: 0.45 },
  { x: 0.25, size: 7, duration: 8400, delay: 2400, drift: 16, opacity: 0.5 },
  { x: 0.36, size: 5, duration: 7200, delay: 600, drift: -10, opacity: 0.55 },
  { x: 0.47, size: 4, duration: 9800, delay: 1900, drift: 12, opacity: 0.4 },
  { x: 0.58, size: 6, duration: 8100, delay: 300, drift: -15, opacity: 0.5 },
  { x: 0.69, size: 5, duration: 8900, delay: 2800, drift: 14, opacity: 0.45 },
  { x: 0.79, size: 7, duration: 7500, delay: 1400, drift: -12, opacity: 0.55 },
  { x: 0.88, size: 4, duration: 9400, delay: 900, drift: 10, opacity: 0.45 },
  { x: 0.94, size: 6, duration: 8300, delay: 2100, drift: -14, opacity: 0.5 },
  { x: 0.31, size: 5, duration: 10400, delay: 3600, drift: 11, opacity: 0.4 },
  { x: 0.63, size: 5, duration: 9600, delay: 3200, drift: -11, opacity: 0.45 },
] as const;

type FlakeProps = {
  x: number;
  size: number;
  duration: number;
  delay: number;
  drift: number;
  opacity: number;
  width: number;
  height: number;
  color: string;
};

function Snowflake({ x, size, duration, delay, drift, opacity, width, height, color }: FlakeProps) {
  const progress = useSharedValue(0);

  useEffect(() => {
    progress.value = withDelay(
      delay,
      withRepeat(withTiming(1, { duration, easing: Easing.linear }), -1, false),
    );
  }, [delay, duration, progress]);

  const animatedStyle = useAnimatedStyle(() => {
    const translateY = -20 + progress.value * (height + 40);
    const translateX = Math.sin(progress.value * Math.PI * 2) * drift;
    return {
      transform: [{ translateY }, { translateX }],
    };
  });

  return (
    <Animated.View
      style={[
        styles.flake,
        {
          left: x * width,
          width: size,
          height: size,
          borderRadius: size / 2,
          opacity,
          backgroundColor: color,
        },
        animatedStyle,
      ]}
    />
  );
}

export function SnowfallOverlay() {
  const christmasMode = useThemeStore((state) => state.christmasMode);
  const darkMode = useThemeStore((state) => state.darkMode);
  const { width, height } = useWindowDimensions();

  if (!christmasMode) return null;

  const flakeColor = darkMode ? '#f4f9f7' : '#d6e3e8';

  return (
    <View pointerEvents="none" style={styles.container}>
      {FLAKES.map((flake, index) => (
        <Snowflake
          key={index}
          {...flake}
          width={width}
          height={height}
          color={flakeColor}
        />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    overflow: 'hidden',
    zIndex: 40,
  },
  flake: {
    position: 'absolute',
    top: 0,
  },
});
