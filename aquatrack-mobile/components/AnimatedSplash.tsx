import { useEffect, useMemo, useState } from 'react';
import { Animated, Easing, Image, StyleSheet, Text, View } from 'react-native';
import { useColors } from '@/constants/theme';
import type { AppColors } from '@/constants/theme';

type AnimatedSplashProps = {
  onFinish: () => void;
};

function createRipple(value: Animated.Value, delay: number) {
  return Animated.loop(
    Animated.sequence([
      Animated.delay(delay),
      Animated.timing(value, {
        toValue: 1,
        duration: 1800,
        easing: Easing.out(Easing.cubic),
        useNativeDriver: true,
      }),
      Animated.timing(value, {
        toValue: 0,
        duration: 1,
        useNativeDriver: true,
      }),
    ])
  );
}

export function AnimatedSplash({ onFinish }: AnimatedSplashProps) {
  const colors = useColors();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const [entrance] = useState(() => new Animated.Value(0));
  const [firstRipple] = useState(() => new Animated.Value(0));
  const [secondRipple] = useState(() => new Animated.Value(0));

  useEffect(() => {
    const entranceAnimation = Animated.timing(entrance, {
      toValue: 1,
      duration: 1400,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    });
    const ripples = Animated.parallel([
      createRipple(firstRipple, 0),
      createRipple(secondRipple, 850),
    ]);

    entranceAnimation.start(({ finished }) => {
      if (finished) onFinish();
    });
    ripples.start();

    return () => {
      entranceAnimation.stop();
      ripples.stop();
    };
  }, [entrance, firstRipple, onFinish, secondRipple]);

  const logoStyle = {
    opacity: entrance,
    transform: [
      {
        scale: entrance.interpolate({
          inputRange: [0, 0.72, 1],
          outputRange: [0.78, 1.04, 1],
        }),
      },
    ],
  };
  const textStyle = {
    opacity: entrance,
    transform: [
      {
        translateY: entrance.interpolate({
          inputRange: [0, 1],
          outputRange: [16, 0],
        }),
      },
    ],
  };

  return (
    <View style={styles.container}>
      <View style={styles.halo} />
      <View style={styles.center}>
        <View style={styles.markStage}>
          {[firstRipple, secondRipple].map((ripple, index) => (
            <Animated.View
              key={index}
              style={[
                styles.ripple,
                {
                  opacity: ripple.interpolate({
                    inputRange: [0, 0.12, 1],
                    outputRange: [0, 0.32, 0],
                  }),
                  transform: [
                    {
                      scale: ripple.interpolate({
                        inputRange: [0, 1],
                        outputRange: [0.9, 1.48],
                      }),
                    },
                  ],
                },
              ]}
            />
          ))}
          <Animated.View style={[styles.logoCard, logoStyle]}>
            <Image
              source={require('../assets/images/splash-logo.png')}
              style={styles.logo}
              resizeMode="contain"
              accessibilityLabel="AquaTrack water meter logo"
            />
          </Animated.View>
        </View>
        <Animated.View style={[styles.brand, textStyle]}>
          <Text style={styles.name}>
            Aqua<Text style={styles.nameAccent}>Track</Text>
          </Text>
          <Text style={styles.tagline}>SMART WATER MONITORING</Text>
        </Animated.View>
      </View>
      <View style={styles.bottomWaveBack} />
      <View style={styles.bottomWaveFront} />
    </View>
  );
}

function createStyles(colors: AppColors) {
  return StyleSheet.create({
  container: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
    backgroundColor: colors.canvas,
  },
  halo: {
    position: 'absolute',
    width: 330,
    height: 330,
    borderRadius: 165,
    backgroundColor: colors.aquaLight,
    opacity: 0.8,
  },
  center: {
    alignItems: 'center',
    marginBottom: 34,
  },
  markStage: {
    width: 300,
    height: 300,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ripple: {
    position: 'absolute',
    width: 205,
    height: 205,
    borderRadius: 103,
    borderWidth: 2,
    borderColor: colors.aqua,
  },
  logoCard: {
    width: 205,
    height: 205,
    overflow: 'hidden',
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: 54,
    backgroundColor: colors.surface,
    shadowColor: colors.oceanDeep,
    shadowOffset: { width: 0, height: 14 },
    shadowOpacity: 0.16,
    shadowRadius: 22,
    elevation: 8,
  },
  logo: {
    width: '100%',
    height: '100%',
  },
  brand: {
    alignItems: 'center',
    marginTop: 4,
  },
  name: {
    color: colors.ink,
    fontSize: 34,
    fontWeight: '800',
    letterSpacing: -1,
  },
  nameAccent: {
    color: colors.ocean,
  },
  tagline: {
    marginTop: 8,
    color: colors.muted,
    fontSize: 10,
    fontWeight: '700',
    letterSpacing: 2.4,
  },
  bottomWaveBack: {
    position: 'absolute',
    width: '150%',
    height: 150,
    bottom: -112,
    borderRadius: 160,
    backgroundColor: colors.aquaLight,
    transform: [{ rotate: '-7deg' }],
  },
  bottomWaveFront: {
    position: 'absolute',
    width: '145%',
    height: 112,
    bottom: -92,
    borderRadius: 160,
    backgroundColor: colors.aqua,
    opacity: 0.22,
    transform: [{ rotate: '5deg' }],
  },
  });
}
