# Credits

`PilotService.kt` and `PilotRules.kt` (doing things in other apps on the phone) are adapted from
[Open Ultron](https://github.com/codeWithNitish01/OpenUltron), Copyright 2026 Nitish, under the
[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0). So are `tools/pilot.py`, `tools/voice_id.py` and
`frontend/src/echo.js` on the laptop. Each file says what was changed. Open Ultron itself builds on
[OpenJarvis](https://github.com/open-jarvis/OpenJarvis) (Apache 2.0).

`tools/tidy.py` (old temporary files, startup apps) and `tools/browser.py` (scrolling and tabs by voice) are also adapted
from Open Ultron under the same licence. The morning brief
(`tools/briefing.py`, `phone/lib/brief.dart`) and alarms by voice (`phone/lib/alarm_clock.dart`) are its ideas in Jarvis's own code.

The phone part also builds on ideas and code from
[OpenPhoneUse](https://github.com/joungminsung/OpenPhoneUse) by joungminsung, under this licence:

```
MIT License

Copyright (c) 2026 joungminsung

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

The voice model for voice ID is WeSpeaker ResNet34, trained on VoxCeleb (CC BY 4.0).
