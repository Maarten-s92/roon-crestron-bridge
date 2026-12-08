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
    [EntityDataType(Id = "crestron:Icon")]
    public sealed class MediaIcon
    {
        public MediaIcon(
            string uri,
            string type,
            ICollection<IconCategory> categories
        )
        {
            Uri = uri;
            Type = type;
            Categories = categories;
        }

        [EntityProperty]
        public ICollection<IconCategory> Categories { get; private set; }

        [EntityProperty]
        public string Type { get; private set; }

        [EntityProperty]
        public string Uri { get; private set; }
    }
}
