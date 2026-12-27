#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="${JAVA_HOME:+$JAVA_HOME/bin:}$PATH"
mkdir -p build/host-test
javac --add-modules jdk.httpserver -d build/host-test src/ru/wokker/nativepilot/{NativeHttp,PilotFilters,SalesNumbers,SalesReadCache,NativeSessionTicket,ReleaseNotice,VitrineWindow}.java tests/*.java
java --add-modules jdk.httpserver -cp build/host-test ru.wokker.nativepilot.PilotContractTest

java -cp build/host-test ru.wokker.nativepilot.SalesReadCacheTest
java -cp build/host-test ru.wokker.nativepilot.SalesNumbersTest
java -cp build/host-test ru.wokker.nativepilot.NativeSessionTicketTest
java -cp build/host-test ru.wokker.nativepilot.ReleaseNoticeTest
java -cp build/host-test ru.wokker.nativepilot.VitrineWindowTest
