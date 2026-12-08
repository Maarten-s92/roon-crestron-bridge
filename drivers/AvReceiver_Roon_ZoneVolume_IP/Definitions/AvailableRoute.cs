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

using System.Collections.Generic;
using Crestron.DeviceDrivers.SDK.EntityModel.Attributes;

namespace RoonZoneVolume
{
    [EntityDataType(Id = "mediaDevice:AvailableRoute")]
    public sealed class AvailableRoute
    {
        public AvailableRoute(
            ICollection<string> audioSources,
            ICollection<string> videoSources,
            bool permanentlyActive
        )
        {
            AudioSources = audioSources;
            VideoSources = videoSources;
            PermanentlyActive = permanentlyActive;
        }

        [EntityProperty]
        public ICollection<string> AudioSources { get; private set; }

        [EntityProperty]
        public bool PermanentlyActive { get; private set; }

        [EntityProperty]
        public ICollection<string> VideoSources { get; private set; }
    }
}
