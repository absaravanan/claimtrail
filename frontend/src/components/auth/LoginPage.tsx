import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowRight, ArrowLeft, Check, Loader2 } from 'lucide-react';
import {
  generateOTP,
  getProfile,
  startGoogleLogin,
  validateOtp,
} from '../../api/auth';
import { APP_NAME } from '../../config/appConfig';
import claimtrailIcon from '../../assets/claimtrail-icon.svg';

const EMAIL_REGEX = /^\w+([.-]?\w+)*@\w+([.-]?\w+)*(\.\w{2,4})+$/;

const GOOGLE_CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID || '';

const SETUP_STEPS = [
  'Creating profile',
  'Setting up workspaces',
  'Provisioning resources',
  'Starting agents',
];

type Screen = 'email' | 'otp' | 'setup';

export interface LoginUserData {
  _id: string;
  email: string;
  name?: string;
  imageUrl?: string;
  lastActiveWorkspaceId?: string;
  workspaces?: Array<{ _id: string; name?: string }>;
}

interface LoginPageProps {
  onLoginSuccess: (userData: LoginUserData) => void;
}

function randomDelays(count: number, totalSeconds: number): number[] {
  const raw = Array.from({ length: count }, () => Math.random());
  const sum = raw.reduce((a, b) => a + b, 0);
  return raw.map((v) => (v / sum) * totalSeconds);
}

function BrandMark({ size = 32 }: { size?: number }) {
  return (
    <span
      aria-hidden="true"
      className="inline-block shrink-0 bg-[var(--alias-text---icons-primary)]"
      style={{
        width: size,
        height: size,
        maskImage: `url("${claimtrailIcon}")`,
        WebkitMaskImage: `url("${claimtrailIcon}")`,
        maskSize: 'contain',
        WebkitMaskSize: 'contain',
        maskRepeat: 'no-repeat',
        WebkitMaskRepeat: 'no-repeat',
        maskPosition: 'center',
        WebkitMaskPosition: 'center',
      }}
    />
  );
}

export function LoginPage({ onLoginSuccess }: LoginPageProps) {
  const [screen, setScreen] = useState<Screen>('email');
  const [email, setEmail] = useState('');
  const [otp, setOtp] = useState('');
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);

  const loginUserDataRef = useRef<LoginUserData | null>(null);

  const handleContinueEmail = useCallback(async () => {
    setError('');
    const trimmed = email.trim();
    if (!trimmed) {
      setError('Email cannot be empty.');
      return;
    }
    if (!EMAIL_REGEX.test(trimmed)) {
      setError('Please enter a valid email address.');
      return;
    }
    if (isLoading) return;
    setIsLoading(true);
    try {
      await generateOTP(trimmed.toLowerCase());
      setScreen('otp');
      setOtp('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send code');
    } finally {
      setIsLoading(false);
    }
  }, [email, isLoading]);

  const handleVerifyOtp = useCallback(async () => {
    setError('');
    if (otp.length !== 6) {
      setError('Enter the 6-digit code we sent you.');
      return;
    }
    if (isLoading) return;
    setIsLoading(true);
    try {
      await validateOtp(email.trim().toLowerCase(), otp);
      const userData = await getProfile().catch(() => null);
      if (!userData) {
        throw new Error('Signed in, but failed to load your profile');
      }
      onLoginSuccess(userData);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Verification failed');
    } finally {
      setIsLoading(false);
    }
  }, [email, otp, isLoading, onLoginSuccess]);

  const handleResendOtp = useCallback(async () => {
    if (isLoading) return;
    setIsLoading(true);
    setError('');
    try {
      await generateOTP(email.trim().toLowerCase());
    } catch {
      setError('Failed to resend code');
    } finally {
      setIsLoading(false);
    }
  }, [email, isLoading]);

  const handleGoogleLogin = useCallback(async () => {
    setError('');
    setIsLoading(true);
    try {
      await startGoogleLogin();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Google sign-in failed');
    } finally {
      setIsLoading(false);
    }
  }, []);

  return (
    <div className="relative flex min-h-screen items-center justify-center px-[20px] py-[32px] bg-[var(--alias-surface-canvas)]">
      <div className="flex w-full max-w-[380px] flex-col items-center">
        <div className="mb-[32px] flex items-center gap-[10px]">
          <BrandMark size={28} />
          <span className="font-['Inter',sans-serif] text-[20px] font-semibold leading-none lowercase tracking-[-0.03em] text-[var(--alias-text---icons-primary)]">
            {APP_NAME}
          </span>
        </div>

        {screen === 'email' && (
          <EmailStep
            email={email}
            onEmailChange={setEmail}
            onContinue={handleContinueEmail}
            onGoogle={handleGoogleLogin}
            error={error}
            isLoading={isLoading}
          />
        )}

        {screen === 'otp' && (
          <OtpStep
            email={email}
            otp={otp}
            onOtpChange={setOtp}
            onVerify={handleVerifyOtp}
            onBack={() => {
              setScreen('email');
              setError('');
              setOtp('');
            }}
            onResend={handleResendOtp}
            error={error}
            isLoading={isLoading}
          />
        )}

        {screen === 'setup' && (
          <SetupStep
            onComplete={() => {
              if (loginUserDataRef.current) {
                onLoginSuccess(loginUserDataRef.current);
              }
            }}
          />
        )}

        <p className="mt-[24px] text-center text-[11px] leading-[16px] text-[var(--alias-text---icons-tertiary)]">
          By continuing, you agree to the Terms of Service and
          <br />
          acknowledge the Privacy Policy.
        </p>
      </div>
    </div>
  );
}

function Card({ children }: { children: React.ReactNode }) {
  return (
    <div className="w-full rounded-[16px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-[24px] shadow-[0_1px_2px_rgba(0,0,0,0.03),0_8px_24px_rgba(0,0,0,0.04)]">
      {children}
    </div>
  );
}

function Title({ title, subtitle }: { title: string; subtitle?: string }) {
  return (
    <div className="mb-[20px] flex flex-col items-center gap-[6px] text-center">
      <h1 className="font-['Inter',sans-serif] text-[18px] font-semibold leading-[24px] tracking-[-0.01em] text-[var(--alias-text---icons-primary)]">
        {title}
      </h1>
      {subtitle && (
        <p className="text-[13px] leading-[18px] text-[var(--alias-text---icons-secondary)]">
          {subtitle}
        </p>
      )}
    </div>
  );
}

const inputClass =
  "w-full h-[40px] rounded-[10px] bg-[var(--alias-surface-canvas)] px-[12px] font-['Inter',sans-serif] text-[13px] text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] outline-none border border-[var(--alias-border-subtle)] focus:border-[var(--alias-text---icons-primary)] transition-colors disabled:opacity-50";

function PrimaryButton({
  onClick,
  disabled,
  loading,
  children,
  trailingIcon = true,
}: {
  onClick: () => void;
  disabled?: boolean;
  loading?: boolean;
  children: React.ReactNode;
  trailingIcon?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled || loading}
      className="inline-flex h-[40px] w-full items-center justify-center gap-[6px] rounded-[10px] bg-[var(--alias-text---icons-primary)] text-[13px] font-medium text-[var(--alias-text---icons-inverse)] transition-opacity hover:opacity-90 disabled:opacity-40 active:scale-[0.99]"
    >
      {loading ? (
        <Loader2 className="size-[14px] animate-spin" strokeWidth={2} />
      ) : (
        <>
          <span>{children}</span>
          {trailingIcon && <ArrowRight className="size-[14px]" strokeWidth={2} />}
        </>
      )}
    </button>
  );
}

function ErrorRow({ error }: { error: string }) {
  if (!error) return null;
  return (
    <p className="mt-[10px] text-center text-[12px] leading-[16px] text-[var(--primitives-error-500)]">
      {error}
    </p>
  );
}

function Divider({ label }: { label: string }) {
  return (
    <div className="my-[18px] flex items-center gap-[10px]">
      <div className="h-px flex-1 bg-[var(--alias-border-subtle)]" />
      <span className="text-[11px] uppercase tracking-[0.12em] text-[var(--alias-text---icons-tertiary)]">
        {label}
      </span>
      <div className="h-px flex-1 bg-[var(--alias-border-subtle)]" />
    </div>
  );
}

function EmailStep({
  email,
  onEmailChange,
  onContinue,
  onGoogle,
  error,
  isLoading,
}: {
  email: string;
  onEmailChange: (v: string) => void;
  onContinue: () => void;
  onGoogle: () => void;
  error: string;
  isLoading: boolean;
}) {
  const isValid = email.trim().length > 0 && EMAIL_REGEX.test(email.trim());

  return (
    <Card>
      <Title title="Sign in or create account" subtitle={`Welcome to ${APP_NAME}. Use your email to continue.`} />

      {GOOGLE_CLIENT_ID && (
        <>
          <GoogleButton onClick={onGoogle} disabled={isLoading} />
          <Divider label="or continue with email" />
        </>
      )}

      <div className="flex flex-col gap-[10px]">
        <input
          type="email"
          placeholder="you@company.com"
          value={email}
          onChange={(e) => onEmailChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') onContinue();
          }}
          disabled={isLoading}
          autoFocus
          autoComplete="email"
          className={inputClass}
        />

        <PrimaryButton
          onClick={onContinue}
          disabled={!isValid}
          loading={isLoading}
        >
          Continue
        </PrimaryButton>
      </div>

      <ErrorRow error={error} />
    </Card>
  );
}

function OtpStep({
  email,
  otp,
  onOtpChange,
  onVerify,
  onBack,
  onResend,
  error,
  isLoading,
}: {
  email: string;
  otp: string;
  onOtpChange: (v: string) => void;
  onVerify: () => void;
  onBack: () => void;
  onResend: () => void;
  error: string;
  isLoading: boolean;
}) {
  const isValid = otp.trim().length === 6;

  return (
    <Card>
      <div className="mb-[4px] flex items-center justify-between">
        <button
          type="button"
          onClick={onBack}
          disabled={isLoading}
          className="inline-flex h-[28px] items-center gap-[4px] rounded-[8px] px-[6px] text-[12px] text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)] transition-colors disabled:opacity-50"
        >
          <ArrowLeft className="size-[13px]" strokeWidth={2} />
          Back
        </button>
        <button
          type="button"
          onClick={onResend}
          disabled={isLoading}
          className="h-[28px] rounded-[8px] px-[8px] text-[12px] text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)] transition-colors disabled:opacity-50"
        >
          Resend code
        </button>
      </div>

      <Title title="Enter verification code" subtitle={`We sent a 6-digit code to ${email}`} />

      <div className="flex flex-col gap-[10px]">
        <input
          type="text"
          inputMode="numeric"
          placeholder="123456"
          value={otp}
          onChange={(e) => {
            const v = e.target.value.replace(/\D/g, '').slice(0, 6);
            onOtpChange(v);
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter') onVerify();
          }}
          maxLength={6}
          disabled={isLoading}
          autoFocus
          className={`${inputClass} text-center tracking-[0.4em] text-[16px] font-semibold`}
        />

        <PrimaryButton
          onClick={onVerify}
          disabled={!isValid}
          loading={isLoading}
        >
          Verify & continue
        </PrimaryButton>
      </div>

      <ErrorRow error={error} />
    </Card>
  );
}

function SetupStep({ onComplete }: { onComplete: () => void }) {
  const [completedIndex, setCompletedIndex] = useState(-1);

  useEffect(() => {
    let cancelled = false;
    const delays = randomDelays(SETUP_STEPS.length, 5);

    async function run() {
      for (let i = 0; i < delays.length; i++) {
        await new Promise((r) => setTimeout(r, delays[i] * 1000));
        if (cancelled) return;
        setCompletedIndex(i);
      }
    }
    run();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (completedIndex === SETUP_STEPS.length - 1) {
      const timer = setTimeout(onComplete, 600);
      return () => clearTimeout(timer);
    }
  }, [completedIndex, onComplete]);

  return (
    <Card>
      <Title title="Setting up your account" subtitle="This takes just a moment." />

      <ul className="flex flex-col gap-[10px]">
        {SETUP_STEPS.map((step, i) => {
          const done = i <= completedIndex;
          const active = i === completedIndex + 1;
          return (
            <li
              key={step}
              className="flex items-center gap-[10px] text-[13px]"
            >
              <span
                className={`flex size-[20px] items-center justify-center rounded-full border ${
                  done
                    ? 'border-[var(--alias-text---icons-primary)] bg-[var(--alias-text---icons-primary)] text-[var(--alias-text---icons-inverse)]'
                    : 'border-[var(--alias-border-subtle)] bg-[var(--alias-surface-canvas)] text-[var(--alias-text---icons-tertiary)]'
                }`}
              >
                {done ? (
                  <Check className="size-[12px]" strokeWidth={2.5} />
                ) : active ? (
                  <Loader2 className="size-[11px] animate-spin" strokeWidth={2} />
                ) : null}
              </span>
              <span
                className={`${
                  done
                    ? 'text-[var(--alias-text---icons-primary)]'
                    : 'text-[var(--alias-text---icons-tertiary)]'
                }`}
              >
                {step}
              </span>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

function GoogleButton({ onClick, disabled }: { onClick: () => void; disabled?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="inline-flex h-[40px] w-full items-center justify-center gap-[8px] rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] text-[13px] font-medium text-[var(--alias-text---icons-primary)] transition-colors hover:bg-[var(--alias-surface-subtle)] disabled:opacity-50"
    >
      <svg width="16" height="16" viewBox="0 0 48 48" aria-hidden="true">
        <path
          fill="#EA4335"
          d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"
        />
        <path
          fill="#4285F4"
          d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"
        />
        <path
          fill="#FBBC05"
          d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"
        />
        <path
          fill="#34A853"
          d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"
        />
      </svg>
      Continue with Google
    </button>
  );
}
