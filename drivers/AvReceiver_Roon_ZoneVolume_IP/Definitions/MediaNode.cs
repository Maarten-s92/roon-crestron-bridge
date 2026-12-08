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
using Crestron.DeviceDrivers.EntityModel.Data;
using Crestron.DeviceDrivers.SDK.EntityModel.Attributes;

namespace RoonZoneVolume
{
    [EntityDataType(Id = "mediaDevice:Node")]
    public sealed class MediaNode
    {
        public MediaNode(
            string entity,
            string name,
            ICollection<ContentAttribute> contentAttributes,
            ICollection<MediaIcon> icons,
            bool externallyRoutedOnly,
            string subContainerId
        )
        {
            Entity = entity;
            Name = name;
            ContentAttributes = contentAttributes;
            Icons = icons;
            ExternallyRoutedOnly = externallyRoutedOnly;
            SubContainerId = subContainerId;
        }

        [EntityProperty]
        public ICollection<ContentAttribute> ContentAttributes { get; private set; }

        [EntityProperty(Type = DriverEntityValueType.Entity)]
        public string Entity { get; private set; }

        [EntityProperty]
        public bool ExternallyRoutedOnly { get; private set; }

        [EntityProperty]
        public ICollection<MediaIcon> Icons { get; private set; }

        [EntityProperty]
        public string Name { get; private set; }

        [EntityProperty]
        public string SubContainerId { get; private set; }
    }
}
