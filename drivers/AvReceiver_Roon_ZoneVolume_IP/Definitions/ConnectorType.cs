#region Copyright
// ---------------------------------------------------------------------------
// Copyright © 2026 to the present, Crestron Electronics®, Inc.
// All Rights Reserved.
// No part of this software may be reproduced in any form, machine
// or natural, without the express written consent of Crestron Electronics.
// Use of this source code is subject to the terms of the Crestron Software
// License Agreement under which you licensed this source code.
// ---------------------------------------------------------------------------
#endregion

using Crestron.DeviceDrivers.SDK.EntityModel.Attributes;

namespace RoonZoneVolume
{
    [EntityDataType(Id = "mediaDevice:ConnectorType")]
    public enum ConnectorType
    {
        Custom,
        AnalogAudio,
        CoaxAudio,
        OpticalAudio,
        CompositeVideo,
        Vga,
        Rgbhv,
        Dvi,
        Hdmi,
        Stream,
        Expander,
        Generic,
        Sdi,
        DisplayPort,
        Usb,
        SVideo,
        ComponentVideo,
        Arc,
    }
}
