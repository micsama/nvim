#!/bin/bash
cd "$(dirname "$0")/.."
xcrun swiftc -typecheck -module-cache-path "${TMPDIR:-/tmp}/flypy-lab-swift-cache" -import-objc-header app/Bridge.h app/{Controller,ContextScorer,Preferences,Composition,FlyEngine,Event,Theme,Panel}.swift shell/{Engine,Strip}.swift
