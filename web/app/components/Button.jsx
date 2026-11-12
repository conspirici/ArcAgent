"use client";

import React from 'react';
import { Loader2 } from './icons';

const VARIANT_CLASS = {
  solid: 'btn-primary',
  primary: 'btn-primary',
  outline: 'btn-outline',
  secondary: 'btn-outline',
  ghost: 'btn-ghost',
  link: 'btn-ghost',
  danger: 'btn-danger',
  success: 'btn-success',
};

export const Button = ({
  children,
  variant = 'solid',
  isLoading = false,
  isError = false,
  loadingText,
  errorText,
  onClick,
  disabled,
  className = '',
  ...props
}) => {
  const variantClass = VARIANT_CLASS[variant] || 'btn-primary';
  const isDisabled = disabled || isLoading;

  return (
    <button
      className={`${variantClass} text-sm font-semibold ${isError ? 'shake-animation' : ''} ${className}`}
      onClick={onClick}
      disabled={isDisabled}
      style={{ textDecoration: 'none', cursor: isDisabled ? 'not-allowed' : 'pointer' }}
      {...props}
    >
      {isLoading && <Loader2 size={16} className="spin-animation" />}
      {isLoading && loadingText ? loadingText : children}
    </button>
  );
}
